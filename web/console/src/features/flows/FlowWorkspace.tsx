import {
  Background,
  BaseEdge,
  Controls,
  EdgeLabelRenderer,
  Handle,
  MarkerType,
  MiniMap,
  Position,
  ReactFlow,
  ReactFlowProvider,
  getBezierPath,
  useReactFlow,
  type Edge,
  type EdgeProps,
  type Node,
  type NodeProps
} from "@xyflow/react";
import "@xyflow/react/dist/style.css";
import ELK, { type ElkNode } from "elkjs/lib/elk.bundled.js";
import {
  Button,
  ButtonGroup,
  Card,
  Divider,
  HTMLSelect,
  Icon,
  InputGroup,
  Switch,
  Tag,
  Tooltip
} from "@blueprintjs/core";
import { IconNames, type IconName } from "@blueprintjs/icons";
import { useEffect, useMemo, useState } from "react";
import type {
  FlowEdgePayload,
  FlowBadge,
  FlowGraphPayload,
  FlowInspectorPayload,
  FlowMetricSummary,
  FlowNodePayload,
  FlowStatus
} from "../../types";

const GRAPH_MODES = [
  "Logical Flow",
  "Runtime Health",
  "Failure / DLQ Path",
  "Security / Custody Path",
  "Fanout / Routing View",
  "Observability View"
];

const LAYER_ORDER = [
  "inflow",
  "jetstream",
  "consumer",
  "runner",
  "policy",
  "routing",
  "sinks",
  "destinations",
  "dlq",
  "observability"
];

const STATUS_ORDER: FlowStatus[] = ["healthy", "warning", "failing", "stale", "disabled", "unknown"];
const elk = new ELK();

type OperationalNodeData = FlowNodePayload & {
  compact: boolean;
  dimmed: boolean;
  highlighted: boolean;
};

type OperationalEdgeData = FlowEdgePayload & {
  animateTraffic: boolean;
  dimmed: boolean;
  showLabel: boolean;
};

type OperationalFlowNode = Node<OperationalNodeData, "operational">;
type OperationalFlowEdge = Edge<OperationalEdgeData, "traffic" | "steering" | "dlq" | "policy" | "observability">;

export function FlowsPage({
  payload,
  onInspect
}: {
  payload: Record<string, unknown>;
  onInspect: (payload: FlowInspectorPayload) => void;
}): JSX.Element {
  return (
    <ReactFlowProvider>
      <FlowWorkspace graph={normalizeGraph(payload)} onInspect={onInspect} />
    </ReactFlowProvider>
  );
}

function FlowWorkspace({
  graph,
  onInspect
}: {
  graph: FlowGraphPayload;
  onInspect: (payload: FlowInspectorPayload) => void;
}): JSX.Element {
  const [mode, setMode] = useState("Runtime Health");
  const [search, setSearch] = useState("");
  const [live, setLive] = useState(true);
  const [showEdgeLabels, setShowEdgeLabels] = useState(true);
  const [trafficAnimation, setTrafficAnimation] = useState(true);
  const [compactNodes, setCompactNodes] = useState(false);
  const [showUtilities, setShowUtilities] = useState(true);
  const [selectedStatus, setSelectedStatus] = useState("all");
  const [hiddenLayers, setHiddenLayers] = useState<Set<string>>(new Set());
  const [focusedIds, setFocusedIds] = useState<Set<string>>(new Set());
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [layoutNodes, setLayoutNodes] = useState<OperationalFlowNode[]>([]);
  const reactFlow = useReactFlow();
  const reducedMotion = usePrefersReducedMotion();

  const baseNodes = useMemo(
    () =>
      buildNodes(graph, {
        compactNodes,
        focusedIds,
        hiddenLayers,
        mode,
        search,
        selectedId,
        selectedStatus
      }),
    [compactNodes, focusedIds, graph, hiddenLayers, mode, search, selectedId, selectedStatus]
  );

  const baseEdges = useMemo(
    () =>
      buildEdges(graph, {
        animateTraffic: live && trafficAnimation && !reducedMotion,
        focusedIds,
        mode,
        showEdgeLabels
      }),
    [focusedIds, graph, live, mode, reducedMotion, showEdgeLabels, trafficAnimation]
  );

  useEffect(() => {
    let alive = true;
    setLayoutNodes(baseNodes);
    void layoutWithElk(baseNodes, baseEdges).then((nextNodes) => {
      if (alive) {
        setLayoutNodes(nextNodes);
        window.requestAnimationFrame(() => {
          void reactFlow.fitView({ padding: 0.18, duration: 0 });
        });
      }
    });
    return () => {
      alive = false;
    };
  }, [baseEdges, baseNodes, reactFlow]);

  useEffect(() => {
    if (!selectedId) {
      onInspect({ inspector_type: "flow-summary", graph, mode });
    }
  }, [graph, mode, onInspect, selectedId]);

  function inspectNode(node: FlowNodePayload): void {
    setSelectedId(node.id);
    setFocusedIds(pathAroundNode(node.id, graph));
    onInspect({
      inspector_type: "flow-node",
      node,
      upstream: (graph.edges ?? []).filter((edge) => edge.target === node.id),
      downstream: (graph.edges ?? []).filter((edge) => edge.source === node.id)
    });
  }

  function inspectEdge(edge: FlowEdgePayload): void {
    const edgeId = edge.id ?? `${edge.source}->${edge.target}`;
    setSelectedId(edgeId);
    setFocusedIds(new Set([edge.source, edge.target, edgeId]));
    onInspect({
      inspector_type: "flow-edge",
      edge,
      source: (graph.nodes ?? []).find((node) => node.id === edge.source),
      target: (graph.nodes ?? []).find((node) => node.id === edge.target)
    });
  }

  function focusSearchResult(): void {
    const needle = search.trim().toLowerCase();
    if (!needle) {
      setFocusedIds(new Set());
      setSelectedId(null);
      return;
    }
    const match = (graph.nodes ?? []).find((node) =>
      [node.id, node.label, node.subtitle, node.type, node.layer]
        .filter(Boolean)
        .some((value) => String(value).toLowerCase().includes(needle))
    );
    if (match) {
      inspectNode(match);
    }
  }

  function focusDlqPath(): void {
    const dlqEdges = (graph.edges ?? []).filter(
      (edge) => edge.type === "dlq" || edge.target.toLowerCase().includes("dlq")
    );
    setFocusedIds(new Set(dlqEdges.flatMap((edge) => [edge.id ?? `${edge.source}->${edge.target}`, edge.source, edge.target])));
  }

  function clearFocus(): void {
    setFocusedIds(new Set());
    setSelectedId(null);
    onInspect({ inspector_type: "flow-summary", graph, mode });
  }

  return (
    <section className="flow-workspace" aria-label="Interactive nats-sinks flow graph">
      <FlowToolbar
        compactNodes={compactNodes}
        edgeLabels={showEdgeLabels}
        live={live}
        mode={mode}
        search={search}
        selectedStatus={selectedStatus}
        trafficAnimation={trafficAnimation && !reducedMotion}
        onClearFocus={clearFocus}
        onCompactNodes={setCompactNodes}
        onEdgeLabels={setShowEdgeLabels}
        onFocusDlq={focusDlqPath}
        onLive={setLive}
        onMode={setMode}
        onSearch={setSearch}
        onSearchSubmit={focusSearchResult}
        onSelectedStatus={setSelectedStatus}
        onShowUtilities={() => setShowUtilities((value) => !value)}
        onTrafficAnimation={setTrafficAnimation}
      />
      <div className="flow-canvas-shell" data-testid="flow-graph-canvas">
        <ReactFlow
          nodes={layoutNodes}
          edges={baseEdges}
          nodeTypes={NODE_TYPES}
          edgeTypes={EDGE_TYPES}
          minZoom={0.25}
          maxZoom={1.8}
          fitView
          fitViewOptions={{ padding: 0.18 }}
          nodesDraggable={false}
          nodesConnectable={false}
          elementsSelectable
          proOptions={{ hideAttribution: true }}
          onNodeClick={(_, node) => inspectNode(node.data)}
          onEdgeClick={(_, edge) => {
            if (edge.data) {
              inspectEdge(edge.data);
            }
          }}
        >
          <Background color="rgba(130, 154, 176, 0.20)" gap={28} size={1} />
          <Controls showInteractive={false} position="bottom-left" />
          <MiniMap
            pannable
            zoomable
            position="bottom-right"
            nodeColor={(node) => statusColor(node.data.status)}
            maskColor="rgba(9, 13, 18, 0.72)"
          />
        </ReactFlow>
        {showUtilities ? (
          <FlowUtilityPanel
            graph={graph}
            hiddenLayers={hiddenLayers}
            mode={mode}
            selectedId={selectedId}
            onHiddenLayers={setHiddenLayers}
            onInspectNode={inspectNode}
          />
        ) : null}
      </div>
      <FlowSeriesDrawer graph={graph} selectedId={selectedId} />
    </section>
  );
}

function FlowToolbar({
  compactNodes,
  edgeLabels,
  live,
  mode,
  search,
  selectedStatus,
  trafficAnimation,
  onClearFocus,
  onCompactNodes,
  onEdgeLabels,
  onFocusDlq,
  onLive,
  onMode,
  onSearch,
  onSearchSubmit,
  onSelectedStatus,
  onShowUtilities,
  onTrafficAnimation
}: {
  compactNodes: boolean;
  edgeLabels: boolean;
  live: boolean;
  mode: string;
  search: string;
  selectedStatus: string;
  trafficAnimation: boolean;
  onClearFocus: () => void;
  onCompactNodes: (value: boolean) => void;
  onEdgeLabels: (value: boolean) => void;
  onFocusDlq: () => void;
  onLive: (value: boolean) => void;
  onMode: (value: string) => void;
  onSearch: (value: string) => void;
  onSearchSubmit: () => void;
  onSelectedStatus: (value: string) => void;
  onShowUtilities: () => void;
  onTrafficAnimation: (value: boolean) => void;
}): JSX.Element {
  const reactFlow = useReactFlow();
  return (
    <div className="flow-toolbar-panel" role="toolbar" aria-label="Flow graph controls">
      <HTMLSelect
        aria-label="Graph mode"
        value={mode}
        onChange={(event) => onMode(event.currentTarget.value)}
        options={GRAPH_MODES}
      />
      <InputGroup
        aria-label="Locate node, sink, route"
        leftIcon={IconNames.SEARCH}
        placeholder="Locate node, sink, route..."
        value={search}
        onChange={(event) => onSearch(event.target.value)}
        onKeyDown={(event) => {
          if (event.key === "Enter") {
            onSearchSubmit();
          }
        }}
        rightElement={
          <Button minimal small icon={IconNames.ARROW_RIGHT} onClick={onSearchSubmit}>
            Find
          </Button>
        }
      />
      <HTMLSelect
        aria-label="Status filter"
        value={selectedStatus}
        onChange={(event) => onSelectedStatus(event.currentTarget.value)}
        options={["all", ...STATUS_ORDER].map((status) => ({
          value: status,
          label: status === "all" ? "All statuses" : status.toUpperCase()
        }))}
      />
      <ButtonGroup>
        <Tooltip content="Fit graph to view">
          <Button icon={IconNames.FULLSCREEN} onClick={() => reactFlow.fitView({ padding: 0.18 })}>
            Fit
          </Button>
        </Tooltip>
        <Tooltip content="Zoom in">
          <Button icon={IconNames.ZOOM_IN} onClick={() => reactFlow.zoomIn()} aria-label="Zoom in" />
        </Tooltip>
        <Tooltip content="Zoom out">
          <Button icon={IconNames.ZOOM_OUT} onClick={() => reactFlow.zoomOut()} aria-label="Zoom out" />
        </Tooltip>
        <Tooltip content="Clear focus and selection">
          <Button icon={IconNames.RESET} onClick={onClearFocus}>
            Reset
          </Button>
        </Tooltip>
      </ButtonGroup>
      <ButtonGroup>
        <Button icon={IconNames.WARNING_SIGN} onClick={onFocusDlq}>
          DLQ path
        </Button>
        <Button icon={IconNames.LAYERS} onClick={onShowUtilities}>
          Tools
        </Button>
      </ButtonGroup>
      <div className="flow-toggle-strip">
        <Switch checked={live} label={live ? "Live" : "Paused"} onChange={() => onLive(!live)} />
        <Switch
          checked={edgeLabels}
          label="Edge labels"
          onChange={() => onEdgeLabels(!edgeLabels)}
        />
        <Switch
          checked={trafficAnimation}
          label="Traffic animation"
          onChange={() => onTrafficAnimation(!trafficAnimation)}
        />
        <Switch checked={compactNodes} label="Compact" onChange={() => onCompactNodes(!compactNodes)} />
      </div>
    </div>
  );
}

function OperationalNode({ data, selected }: NodeProps<OperationalFlowNode>): JSX.Element {
  const status = normalizeStatus(data.status);
  const badges = data.badges?.length ? data.badges : defaultBadges(data.metrics);
  return (
    <Tooltip content={`${data.label}: ${data.subtitle ?? data.type ?? "flow node"} (${status})`}>
      <div
        className={[
          "flow-object-node",
          `flow-object-node-${status}`,
          selected || data.highlighted ? "flow-object-node-selected" : "",
          data.dimmed ? "flow-object-node-dimmed" : "",
          data.compact ? "flow-object-node-compact" : ""
        ].join(" ")}
        data-testid={`flow-node-${data.id}`}
      >
        <Handle type="target" position={Position.Left} className="flow-handle" />
        <div className="flow-node-status-ring" aria-hidden="true">
          <Icon icon={iconForNode(data)} size={data.compact ? 18 : 22} />
        </div>
        <div className="flow-node-copy">
          <strong>{data.label}</strong>
          <span>{data.subtitle ?? data.type ?? data.layer ?? "stage"}</span>
        </div>
        <div className="flow-node-badges">
          <Tag minimal intent={intentForStatus(status)}>
            {status.toUpperCase()}
          </Tag>
          {badges.slice(0, data.compact ? 1 : 2).map((badge) => (
            <Tag key={badge.label} minimal intent={badge.intent ?? "none"}>
              {badge.label}
            </Tag>
          ))}
        </div>
        <Handle type="source" position={Position.Right} className="flow-handle" />
      </div>
    </Tooltip>
  );
}

function TrafficEdge(props: EdgeProps<OperationalFlowEdge>): JSX.Element {
  const [path, labelX, labelY] = getBezierPath(props);
  const status = normalizeStatus(props.data?.status);
  const width = Math.max(1.2, Math.min(Number(props.data?.width_hint ?? 2), 7));
  const label = props.data?.showLabel ? props.label ?? props.data?.label : null;
  const animated = Boolean(props.data?.animateTraffic && status !== "disabled" && status !== "unknown");
  return (
    <>
      <BaseEdge
        id={props.id}
        path={path}
        markerEnd={props.markerEnd}
        className={[
          "flow-edge-path",
          `flow-edge-path-${status}`,
          props.selected ? "flow-edge-path-selected" : "",
          animated ? "flow-edge-path-animated" : "",
          props.data?.dimmed ? "flow-edge-path-dimmed" : ""
        ].join(" ")}
        style={{ strokeWidth: width }}
      />
      {animated ? (
        <circle className="flow-edge-particle" r="3">
          <animateMotion dur="2.8s" repeatCount="indefinite" path={path} />
        </circle>
      ) : null}
      {label ? (
        <EdgeLabelRenderer>
          <button
            className={`flow-edge-label flow-edge-label-${status}`}
            style={{ transform: `translate(-50%, -50%) translate(${labelX}px, ${labelY}px)` }}
            type="button"
          >
            {String(label)}
          </button>
        </EdgeLabelRenderer>
      ) : null}
    </>
  );
}

function FlowUtilityPanel({
  graph,
  hiddenLayers,
  mode,
  selectedId,
  onHiddenLayers,
  onInspectNode
}: {
  graph: FlowGraphPayload;
  hiddenLayers: Set<string>;
  mode: string;
  selectedId: string | null;
  onHiddenLayers: (layers: Set<string>) => void;
  onInspectNode: (node: FlowNodePayload) => void;
}): JSX.Element {
  const layers = LAYER_ORDER.filter((layer) => (graph.nodes ?? []).some((node) => node.layer === layer));
  return (
    <Card className="flow-utility-panel" elevation={2}>
      <div className="flow-panel-tabs">
        <Tag intent="primary">Layers</Tag>
        <Tag>Selection</Tag>
        <Tag>Search</Tag>
        <Tag>Histogram</Tag>
        <Tag>Info</Tag>
      </div>
      <Divider />
      <div className="flow-layer-list">
        {layers.map((layer) => (
          <Switch
            key={layer}
            checked={!hiddenLayers.has(layer)}
            label={layer}
            onChange={() => {
              const next = new Set(hiddenLayers);
              if (next.has(layer)) {
                next.delete(layer);
              } else {
                next.add(layer);
              }
              onHiddenLayers(next);
            }}
          />
        ))}
      </div>
      <Divider />
      <p className="muted">Mode: {mode}. Read-only view. Metrics are observational only.</p>
      <p className="muted">Selected: {selectedId ?? "none"}</p>
      <div className="flow-search-results">
        {(graph.nodes ?? []).slice(0, 8).map((node) => (
          <Button key={node.id} small minimal icon={iconForNode(node)} onClick={() => onInspectNode(node)}>
            {node.label}
          </Button>
        ))}
      </div>
    </Card>
  );
}

function FlowSeriesDrawer({
  graph,
  selectedId
}: {
  graph: FlowGraphPayload;
  selectedId: string | null;
}): JSX.Element {
  const selectedNode = (graph.nodes ?? []).find((node) => node.id === selectedId);
  const selectedEdge = (graph.edges ?? []).find((edge) => (edge.id ?? `${edge.source}->${edge.target}`) === selectedId);
  const metrics = selectedNode?.metrics ?? selectedEdge?.metrics;
  return (
    <Card className="flow-series-drawer" data-testid="flow-series-drawer">
      <div>
        <Tag intent="primary">Series</Tag>
        <span>{selectedNode?.label ?? selectedEdge?.label ?? "No selection"}</span>
      </div>
      {metrics ? (
        <div className="flow-series-bars" aria-label="Selected flow metric series">
          <SeriesBar label="msg/s" value={metrics.rate_out_per_sec ?? metrics.rate_per_sec ?? 0} max={100} />
          <SeriesBar label="failures" value={metrics.failed ?? 0} max={20} />
          <SeriesBar label="retries" value={metrics.retries ?? 0} max={20} />
          <SeriesBar label="DLQ" value={metrics.dlq ?? 0} max={20} />
        </div>
      ) : (
        <span className="muted">No history available</span>
      )}
    </Card>
  );
}

function SeriesBar({ label, value, max }: { label: string; value: number; max: number }): JSX.Element {
  const width = `${Math.max(4, Math.min(100, (value / max) * 100))}%`;
  return (
    <div className="flow-series-row">
      <span>{label}</span>
      <div className="flow-series-track">
        <div className="flow-series-value" style={{ width }} />
      </div>
      <strong>{formatMetric(value)}</strong>
    </div>
  );
}

function buildNodes(
  graph: FlowGraphPayload,
  options: {
    compactNodes: boolean;
    focusedIds: Set<string>;
    hiddenLayers: Set<string>;
    mode: string;
    search: string;
    selectedId: string | null;
    selectedStatus: string;
  }
): OperationalFlowNode[] {
  const visibleNodes = (graph.nodes ?? []).filter((node) => {
    const status = normalizeStatus(node.status);
    return !options.hiddenLayers.has(node.layer ?? "") && (options.selectedStatus === "all" || status === options.selectedStatus);
  });
  const query = options.search.trim().toLowerCase();
  const hasFocus = options.focusedIds.size > 0;
  return visibleNodes.map((node, index) => {
    const layer = node.layer ?? layerForNode(node);
    const layerIndex = Math.max(0, LAYER_ORDER.indexOf(layer));
    const layerOrdinal = visibleNodes.filter((candidate) => (candidate.layer ?? layerForNode(candidate)) === layer).indexOf(node);
    const highlighted =
      options.focusedIds.has(node.id) ||
      Boolean(query && [node.id, node.label, node.subtitle, node.type].filter(Boolean).some((value) => String(value).toLowerCase().includes(query)));
    const dimmed =
      (hasFocus && !options.focusedIds.has(node.id)) ||
      (options.mode === "Failure / DLQ Path" && normalizeStatus(node.status) === "healthy" && !node.id.toLowerCase().includes("dlq"));
    return {
      id: node.id,
      type: "operational",
      position: { x: layerIndex * 260, y: layerOrdinal * 128 + (index % 2) * 12 },
      data: {
        ...node,
        compact: options.compactNodes,
        dimmed,
        highlighted
      }
    };
  });
}

function buildEdges(
  graph: FlowGraphPayload,
  options: {
    animateTraffic: boolean;
    focusedIds: Set<string>;
    mode: string;
    showEdgeLabels: boolean;
  }
): OperationalFlowEdge[] {
  const visibleNodeIds = new Set((graph.nodes ?? []).map((node) => node.id));
  const hasFocus = options.focusedIds.size > 0;
  return (graph.edges ?? [])
    .filter((edge) => visibleNodeIds.has(edge.source) && visibleNodeIds.has(edge.target))
    .map((edge) => {
      const id = edge.id ?? `${edge.source}->${edge.target}`;
      const type = edgeType(edge);
      const status = normalizeStatus(edge.status);
      const dimmed =
        (hasFocus && !options.focusedIds.has(id) && !options.focusedIds.has(edge.source) && !options.focusedIds.has(edge.target)) ||
        (options.mode === "Failure / DLQ Path" && type !== "dlq" && status === "healthy");
      return {
        id,
        source: edge.source,
        target: edge.target,
        type,
        label: edge.label ?? edge.steering?.route_name ?? edge.steering?.summary ?? "",
        markerEnd: {
          type: MarkerType.ArrowClosed,
          width: 14,
          height: 14
        },
        data: {
          ...edge,
          id,
          animateTraffic: options.animateTraffic && Boolean(edge.animated) && !dimmed,
          dimmed,
          showLabel: options.showEdgeLabels
        }
      };
    });
}

async function layoutWithElk(nodes: OperationalFlowNode[], edges: OperationalFlowEdge[]): Promise<OperationalFlowNode[]> {
  if (nodes.length === 0) {
    return nodes;
  }
  const graph: ElkNode = {
    id: "root",
    layoutOptions: {
      "elk.algorithm": "layered",
      "elk.direction": "RIGHT",
      "elk.layered.spacing.nodeNodeBetweenLayers": "92",
      "elk.spacing.nodeNode": "34"
    },
    children: nodes.map((node) => ({
      id: node.id,
      width: node.data.compact ? 150 : 190,
      height: node.data.compact ? 72 : 96
    })),
    edges: edges.map((edge) => ({
      id: edge.id,
      sources: [edge.source],
      targets: [edge.target]
    }))
  };
  try {
    const layout = await elk.layout(graph);
    const positions = new Map((layout.children ?? []).map((node) => [node.id, node]));
    return nodes.map((node) => {
      const positioned = positions.get(node.id);
      return positioned
        ? { ...node, position: { x: positioned.x ?? node.position.x, y: positioned.y ?? node.position.y } }
        : node;
    });
  } catch {
    return nodes;
  }
}

function normalizeGraph(payload: Record<string, unknown>): FlowGraphPayload {
  const nodes = Array.isArray(payload.nodes) ? (payload.nodes as FlowNodePayload[]) : [];
  const edges = Array.isArray(payload.edges) ? (payload.edges as FlowEdgePayload[]) : [];
  return {
    ...payload,
    nodes: nodes.map(normalizeNode),
    edges: edges.map(normalizeEdge)
  };
}

function normalizeNode(node: FlowNodePayload): FlowNodePayload {
  return {
    ...node,
    layer: node.layer ?? layerForNode(node),
    status: normalizeStatus(node.status),
    subtitle: node.subtitle ?? node.kind ?? node.type ?? "stage",
    type: node.type ?? node.kind ?? "stage"
  };
}

function normalizeEdge(edge: FlowEdgePayload): FlowEdgePayload {
  return {
    ...edge,
    id: edge.id ?? `${edge.source}->${edge.target}`,
    status: normalizeStatus(edge.status ?? "unknown"),
    type: edge.type ?? "traffic"
  };
}

function pathAroundNode(nodeId: string, graph: FlowGraphPayload): Set<string> {
  const ids = new Set([nodeId]);
  for (const edge of graph.edges ?? []) {
    const edgeId = edge.id ?? `${edge.source}->${edge.target}`;
    if (edge.source === nodeId || edge.target === nodeId) {
      ids.add(edgeId);
      ids.add(edge.source);
      ids.add(edge.target);
    }
  }
  return ids;
}

function layerForNode(node: FlowNodePayload): string {
  const value = `${node.id} ${node.type ?? ""} ${node.kind ?? ""}`.toLowerCase();
  if (value.includes("dlq") || value.includes("dead")) return "dlq";
  if (value.includes("metric") || value.includes("observ")) return "observability";
  if (value.includes("sink:") || value.includes("sink")) return "sinks";
  if (value.includes("destination") || value.includes("table") || value.includes("bucket") || value.includes("file")) return "destinations";
  if (value.includes("route") || value.includes("fanout") || value.includes("priority")) return "routing";
  if (value.includes("policy") || value.includes("authentic") || value.includes("encrypt") || value.includes("size")) return "policy";
  if (value.includes("runner") || value.includes("envelope")) return "runner";
  if (value.includes("consumer")) return "consumer";
  if (value.includes("stream") || value.includes("jetstream")) return "jetstream";
  return "inflow";
}

function edgeType(edge: FlowEdgePayload): OperationalFlowEdge["type"] {
  const type = (edge.type ?? "traffic").toLowerCase();
  if (type.includes("dlq")) return "dlq";
  if (type.includes("policy")) return "policy";
  if (type.includes("observ")) return "observability";
  if (type.includes("steer") || type.includes("route")) return "steering";
  return "traffic";
}

function iconForNode(node: FlowNodePayload): IconName {
  const layer = node.layer ?? layerForNode(node);
  if (layer === "inflow") return IconNames.CLOUD;
  if (layer === "jetstream") return IconNames.DATA_CLOUD;
  if (layer === "consumer") return IconNames.GIT_BRANCH;
  if (layer === "runner") return IconNames.PULSE;
  if (layer === "policy") return IconNames.SHIELD;
  if (layer === "routing") return IconNames.FLOW_BRANCH;
  if (layer === "sinks") return IconNames.DATABASE;
  if (layer === "destinations") return IconNames.CUBE;
  if (layer === "dlq") return IconNames.WARNING_SIGN;
  if (layer === "observability") return IconNames.SEND_TO_GRAPH;
  return IconNames.FLOWS;
}

function normalizeStatus(status: unknown): FlowStatus {
  const rendered = String(status ?? "unknown").toLowerCase();
  return STATUS_ORDER.includes(rendered as FlowStatus) ? (rendered as FlowStatus) : "unknown";
}

function intentForStatus(status: FlowStatus): "none" | "primary" | "success" | "warning" | "danger" {
  if (status === "healthy") return "success";
  if (status === "warning" || status === "stale") return "warning";
  if (status === "failing") return "danger";
  if (status === "disabled") return "none";
  return "primary";
}

function statusColor(status: unknown): string {
  const rendered = normalizeStatus(status);
  if (rendered === "healthy") return "#2dcc70";
  if (rendered === "warning") return "#f0b84f";
  if (rendered === "failing") return "#ff6b6b";
  if (rendered === "stale") return "#b589ff";
  if (rendered === "disabled") return "#60717f";
  return "#7aa7d9";
}

function defaultBadges(metrics: FlowMetricSummary | undefined): FlowBadge[] {
  if (!metrics) return [{ label: "UNKNOWN", intent: "primary" }];
  const rate = metrics.rate_out_per_sec ?? metrics.rate_per_sec ?? metrics.rate_in_per_sec;
  const dlq = metrics.dlq ?? 0;
  const failed = metrics.failed ?? 0;
  const badges: FlowBadge[] = [];
  if (typeof rate === "number") badges.push({ label: `${formatMetric(rate)} msg/s`, intent: "success" });
  if (failed > 0) badges.push({ label: `${formatMetric(failed)} failed`, intent: "danger" });
  if (dlq > 0) badges.push({ label: `DLQ ${formatMetric(dlq)}`, intent: "warning" });
  return badges.length ? badges : [{ label: "UNAVAILABLE", intent: "none" }];
}

function formatMetric(value: unknown): string {
  if (typeof value !== "number" || !Number.isFinite(value)) return "Unavailable";
  if (value >= 1000) return `${(value / 1000).toFixed(1)}k`;
  return Number.isInteger(value) ? String(value) : value.toFixed(1);
}

function usePrefersReducedMotion(): boolean {
  const [reduced, setReduced] = useState(false);
  useEffect(() => {
    const media = window.matchMedia("(prefers-reduced-motion: reduce)");
    setReduced(media.matches);
    const listener = (): void => setReduced(media.matches);
    media.addEventListener("change", listener);
    return () => media.removeEventListener("change", listener);
  }, []);
  return reduced;
}

const NODE_TYPES = {
  operational: OperationalNode
};

const EDGE_TYPES = {
  traffic: TrafficEdge,
  steering: TrafficEdge,
  dlq: TrafficEdge,
  policy: TrafficEdge,
  observability: TrafficEdge
};
