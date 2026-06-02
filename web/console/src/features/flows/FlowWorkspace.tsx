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
  applyNodeChanges,
  getBezierPath,
  useReactFlow,
  type Edge,
  type EdgeProps,
  type NodeChange,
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
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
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
type SelectedElement = { kind: "node" | "edge"; id: string };
type NodePosition = { x: number; y: number };
type ToolTab = "layers" | "selection" | "search" | "histogram" | "info";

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
  const [showUtilities, setShowUtilities] = useLocalStorageBoolean(
    "nats-sinks-console.flows.toolsOpen",
    false
  );
  const [selectedStatus, setSelectedStatus] = useState("all");
  const [hiddenLayers, setHiddenLayers] = useState<Set<string>>(new Set(["policy"]));
  const [focusedIds, setFocusedIds] = useState<Set<string>>(new Set());
  const [selectedElement, setSelectedElement] = useState<SelectedElement | null>(null);
  const [layoutNodes, setLayoutNodes] = useState<OperationalFlowNode[]>([]);
  const [autoPositions, setAutoPositions] = useState<Record<string, NodePosition>>({});
  const [manualPositions, setManualPositions] = useState<Record<string, NodePosition>>({});
  const [layoutRun, setLayoutRun] = useState(0);
  const [layoutGeneration, setLayoutGeneration] = useState(0);
  const isDraggingNode = useRef(false);
  const didFitInitialLayout = useRef(false);
  const pendingFit = useRef(false);
  const reactFlow = useReactFlow();
  const reducedMotion = usePrefersReducedMotion();
  const selectedId = selectedElement?.id ?? null;
  const layoutSignature = useMemo(() => layoutSignatureFor(graph, compactNodes), [compactNodes, graph]);
  const effectiveHiddenLayers = useMemo(() => {
    const next = new Set(hiddenLayers);
    if (mode === "Security / Custody Path") {
      next.delete("policy");
    }
    return next;
  }, [hiddenLayers, mode]);

  const baseNodes = useMemo(
    () =>
      buildNodes(graph, {
        compactNodes,
        focusedIds,
        hiddenLayers: effectiveHiddenLayers,
        mode,
        search,
        selectedId,
        selectedStatus
      }),
    [compactNodes, effectiveHiddenLayers, focusedIds, graph, mode, search, selectedId, selectedStatus]
  );

  const baseEdges = useMemo(
    () =>
      buildEdges(graph, {
        animateTraffic: live && trafficAnimation && !reducedMotion,
        hiddenLayers: effectiveHiddenLayers,
        focusedIds,
        mode,
        selectedId,
        selectedStatus,
        showEdgeLabels
      }),
    [effectiveHiddenLayers, focusedIds, graph, live, mode, reducedMotion, selectedId, selectedStatus, showEdgeLabels, trafficAnimation]
  );

  useEffect(() => {
    if (!isDraggingNode.current) {
      setLayoutNodes(applyKnownPositions(baseNodes, autoPositions, manualPositions));
    }
  }, [autoPositions, baseNodes, manualPositions]);

  useEffect(() => {
    let alive = true;
    void layoutWithElk(baseNodes, baseEdges).then((nextNodes) => {
      if (!alive) {
        return;
      }
      setAutoPositions(positionsFromNodes(nextNodes));
      setLayoutGeneration((value) => value + 1);
      if (!didFitInitialLayout.current || layoutRun > 0) {
        didFitInitialLayout.current = true;
        pendingFit.current = true;
      }
    });
    return () => {
      alive = false;
    };
  }, [layoutRun, layoutSignature, reactFlow]);

  useEffect(() => {
    if (!pendingFit.current || layoutNodes.length === 0) {
      return;
    }
    pendingFit.current = false;
    const timer = window.setTimeout(() => {
      window.requestAnimationFrame(() => {
        void reactFlow.fitView({ padding: 0.35, duration: 0 }).then(() => {
          const viewport = reactFlow.getViewport();
          if (viewport.x < 72) {
            void reactFlow.setViewport({ ...viewport, x: 72 }, { duration: 0 });
          }
        });
      });
    }, 0);
    return () => window.clearTimeout(timer);
  }, [layoutGeneration, layoutNodes.length, reactFlow]);

  useEffect(() => {
    if (!selectedElement) {
      onInspect({ inspector_type: "flow-summary", graph, mode });
      return;
    }
    if (selectedElement.kind === "node") {
      const node = (graph.nodes ?? []).find((candidate) => candidate.id === selectedElement.id);
      if (node) {
        onInspect(nodeInspectorPayload(node, graph));
        return;
      }
    } else {
      const edge = findEdge(graph, selectedElement.id);
      if (edge) {
        onInspect(edgeInspectorPayload(edge, graph));
        return;
      }
    }
    onInspect({
      inspector_type: "flow-missing-selection",
      selected: selectedElement,
      graph,
      mode
    });
  }, [graph, mode, onInspect, selectedElement]);

  function inspectNode(node: FlowNodePayload): void {
    setSelectedElement({ kind: "node", id: node.id });
    setFocusedIds(pathAroundNode(node.id, graph));
    onInspect(nodeInspectorPayload(node, graph));
  }

  function inspectEdge(edge: FlowEdgePayload): void {
    const edgeId = edge.id ?? `${edge.source}->${edge.target}`;
    setSelectedElement({ kind: "edge", id: edgeId });
    setFocusedIds(new Set([edge.source, edge.target, edgeId]));
    onInspect(edgeInspectorPayload(edge, graph));
  }

  function focusSearchResult(): void {
    const needle = search.trim().toLowerCase();
    if (!needle) {
      setFocusedIds(new Set());
      setSelectedElement(null);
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
    setSelectedElement(null);
    onInspect({ inspector_type: "flow-summary", graph, mode });
  }

  function resetLayout(): void {
    setManualPositions({});
    setLayoutRun((value) => value + 1);
  }

  const onNodesChange = useCallback((changes: NodeChange<OperationalFlowNode>[]) => {
    setLayoutNodes((nodes) => applyNodeChanges(changes, nodes) as OperationalFlowNode[]);
  }, []);

  function onNodeDragStart(): void {
    isDraggingNode.current = true;
  }

  function onNodeDragStop(_: MouseEvent | TouchEvent, node: OperationalFlowNode): void {
    isDraggingNode.current = false;
    setManualPositions((positions) => ({
      ...positions,
      [node.id]: node.position
    }));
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
        showUtilities={showUtilities}
        trafficAnimation={trafficAnimation && !reducedMotion}
        onClearFocus={clearFocus}
        onCompactNodes={setCompactNodes}
        onEdgeLabels={setShowEdgeLabels}
        onFocusDlq={focusDlqPath}
        onLive={setLive}
        onMode={setMode}
        onResetLayout={resetLayout}
        onSearch={setSearch}
        onSearchSubmit={focusSearchResult}
        onSelectedStatus={setSelectedStatus}
        onShowUtilities={() => setShowUtilities((value) => !value)}
        onTrafficAnimation={setTrafficAnimation}
      />
      <div
        className="flow-canvas-shell"
        data-layout-generation={layoutGeneration}
        data-testid="flow-graph-canvas"
      >
        <ReactFlow
          nodes={layoutNodes}
          edges={baseEdges}
          nodeTypes={NODE_TYPES}
          edgeTypes={EDGE_TYPES}
          minZoom={0.25}
          maxZoom={1.8}
          fitView
          fitViewOptions={{ padding: 0.3 }}
          nodeDragThreshold={1}
          nodesDraggable
          nodesConnectable={false}
          elementsSelectable
          panOnDrag={[2]}
          proOptions={{ hideAttribution: true }}
          onNodesChange={onNodesChange}
          onNodeDragStart={onNodeDragStart}
          onNodeDragStop={onNodeDragStop}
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
            selectedElement={selectedElement}
            onHiddenLayers={setHiddenLayers}
            onClearSelection={clearFocus}
            onFocusIds={setFocusedIds}
            onInspectEdge={inspectEdge}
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
  showUtilities,
  trafficAnimation,
  onClearFocus,
  onCompactNodes,
  onEdgeLabels,
  onFocusDlq,
  onLive,
  onMode,
  onResetLayout,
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
  showUtilities: boolean;
  trafficAnimation: boolean;
  onClearFocus: () => void;
  onCompactNodes: (value: boolean) => void;
  onEdgeLabels: (value: boolean) => void;
  onFocusDlq: () => void;
  onLive: (value: boolean) => void;
  onMode: (value: string) => void;
  onResetLayout: () => void;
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
        aria-label="Status focus"
        value={selectedStatus}
        onChange={(event) => onSelectedStatus(event.currentTarget.value)}
        options={["all", ...STATUS_ORDER].map((status) => ({
          value: status,
          label: status === "all" ? "All statuses" : status.toUpperCase()
        }))}
      />
      {selectedStatus !== "all" ? (
        <Tag intent="warning">Status focus: {selectedStatus.toUpperCase()}</Tag>
      ) : null}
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
        <Tooltip content="Restore automatic graph layout">
          <Button icon={IconNames.LAYOUT} onClick={onResetLayout}>
            Auto layout
          </Button>
        </Tooltip>
        <Tooltip content="Clear focus and selection">
          <Button icon={IconNames.CROSS} onClick={onClearFocus}>
            Clear
          </Button>
        </Tooltip>
      </ButtonGroup>
      <ButtonGroup>
        <Button icon={IconNames.WARNING_SIGN} onClick={onFocusDlq}>
          DLQ path
        </Button>
        <Button
          active={showUtilities}
          aria-expanded={showUtilities}
          icon={IconNames.LAYERS}
          onClick={onShowUtilities}
        >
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
          "flow-node-hitbox",
          "flow-node-drag-handle",
          selected || data.highlighted ? "flow-node-hitbox-selected" : "",
          data.dimmed ? "flow-node-hitbox-dimmed" : "",
          data.compact ? "flow-node-hitbox-compact" : ""
        ].join(" ")}
        data-node-id={data.id}
        data-testid="flow-node-hitbox"
      >
        <div
          className={[
            "flow-object-node",
            "flow-node-drag-handle",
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
      </div>
    </Tooltip>
  );
}

function TrafficEdge(props: EdgeProps<OperationalFlowEdge>): JSX.Element {
  const [path, labelX, labelY] = getBezierPath(props);
  const status = normalizeStatus(props.data?.status);
  const width = Math.max(1.2, Math.min(Number(props.data?.width_hint ?? 2), 7));
  const label = props.data?.showLabel ? props.label ?? props.data?.label : null;
  const animated = Boolean(
    props.data?.animateTraffic && status !== "disabled" && status !== "unknown" && status !== "stale"
  );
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
          <span
            className={`flow-edge-label flow-edge-label-${status}`}
            data-testid={`flow-edge-label-${props.id}`}
            style={{ transform: `translate(-50%, -50%) translate(${labelX}px, ${labelY - 18}px)` }}
          >
            {String(label)}
          </span>
        </EdgeLabelRenderer>
      ) : null}
    </>
  );
}

function FlowUtilityPanel({
  graph,
  hiddenLayers,
  mode,
  selectedElement,
  onClearSelection,
  onFocusIds,
  onHiddenLayers,
  onInspectEdge,
  onInspectNode
}: {
  graph: FlowGraphPayload;
  hiddenLayers: Set<string>;
  mode: string;
  selectedElement: SelectedElement | null;
  onClearSelection: () => void;
  onFocusIds: (ids: Set<string>) => void;
  onHiddenLayers: (layers: Set<string>) => void;
  onInspectEdge: (edge: FlowEdgePayload) => void;
  onInspectNode: (node: FlowNodePayload) => void;
}): JSX.Element {
  const [activeTab, setActiveTab] = useState<ToolTab>("layers");
  const [panelSearch, setPanelSearch] = useState("");
  const layers = LAYER_ORDER.filter((layer) => (graph.nodes ?? []).some((node) => node.layer === layer));
  const selectedNode =
    selectedElement?.kind === "node"
      ? (graph.nodes ?? []).find((node) => node.id === selectedElement.id)
      : undefined;
  const selectedEdge =
    selectedElement?.kind === "edge" ? findEdge(graph, selectedElement.id) : undefined;
  const searchResults = searchGraph(graph, panelSearch);
  return (
    <Card className="flow-utility-panel" elevation={2} data-testid="flow-tools-panel">
      <div className="flow-panel-tabs" role="tablist" aria-label="Flow tools">
        {(["layers", "selection", "search", "histogram", "info"] as ToolTab[]).map((tab) => (
          <Button
            key={tab}
            small
            minimal
            active={activeTab === tab}
            role="tab"
            onClick={() => setActiveTab(tab)}
          >
            {titleCase(tab)}
          </Button>
        ))}
      </div>
      <Divider />
      {activeTab === "layers" ? (
        <>
          <div className="flow-layer-list">
            {layers.map((layer) => (
              <Switch
                key={layer}
                checked={!hiddenLayers.has(layer)}
                label={titleCase(layer)}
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
          <p className="muted">Layer toggles de-emphasize graph sections. They do not change nats-sinks behavior.</p>
        </>
      ) : null}
      {activeTab === "selection" ? (
        <SelectionTool
          edge={selectedEdge}
          graph={graph}
          node={selectedNode}
          selectedElement={selectedElement}
          onClearSelection={onClearSelection}
          onFocusIds={onFocusIds}
        />
      ) : null}
      {activeTab === "search" ? (
        <>
          <InputGroup
            aria-label="Search graph tools"
            leftIcon={IconNames.SEARCH}
            placeholder="Search labels, routes, statuses..."
            value={panelSearch}
            onChange={(event) => setPanelSearch(event.target.value)}
          />
          <div className="flow-search-results">
            {searchResults.length ? (
              searchResults.slice(0, 10).map((result) => (
                <Button
                  key={`${result.kind}:${result.id}`}
                  small
                  minimal
                  icon={result.kind === "node" ? iconForNode(result.node) : IconNames.FLOW_LINEAR}
                  onClick={() => {
                    if (result.kind === "node") {
                      onInspectNode(result.node);
                    } else {
                      onInspectEdge(result.edge);
                    }
                  }}
                >
                  {result.label}
                </Button>
              ))
            ) : (
              <p className="muted">No matching graph objects.</p>
            )}
          </div>
        </>
      ) : null}
      {activeTab === "histogram" ? <HistogramTool graph={graph} /> : null}
      {activeTab === "info" ? <InfoTool mode={mode} /> : null}
    </Card>
  );
}

function MetricLine({ label, value }: { label: string; value: string }): JSX.Element {
  return (
    <div className="inspector-metric-line">
      <span>{label}</span>
      <strong>{value}</strong>
    </div>
  );
}

function SelectionTool({
  edge,
  graph,
  node,
  selectedElement,
  onClearSelection,
  onFocusIds
}: {
  edge?: FlowEdgePayload;
  graph: FlowGraphPayload;
  node?: FlowNodePayload;
  selectedElement: SelectedElement | null;
  onClearSelection: () => void;
  onFocusIds: (ids: Set<string>) => void;
}): JSX.Element {
  if (!selectedElement) {
    return <p className="muted">No node or edge selected.</p>;
  }
  if (node) {
    const upstream = (graph.edges ?? []).filter((edgeCandidate) => edgeCandidate.target === node.id);
    const downstream = (graph.edges ?? []).filter((edgeCandidate) => edgeCandidate.source === node.id);
    return (
      <div className="flow-tool-stack">
        <MetricLine label="Label" value={node.label} />
        <MetricLine label="Type" value={node.subtitle ?? node.type ?? "node"} />
        <MetricLine label="Status" value={String(node.status).toUpperCase()} />
        <MetricLine label="Rate" value={formatMetric(node.metrics?.rate_out_per_sec ?? node.metrics?.rate_per_sec)} />
        <MetricLine label="Upstream" value={String(upstream.length)} />
        <MetricLine label="Downstream" value={String(downstream.length)} />
        <div className="flow-tool-actions">
          <Button small icon={IconNames.ARROW_LEFT} onClick={() => onFocusIds(new Set(upstream.flatMap(edge => [edge.id ?? `${edge.source}->${edge.target}`, edge.source, edge.target])))}>Focus upstream</Button>
          <Button small icon={IconNames.ARROW_RIGHT} onClick={() => onFocusIds(new Set(downstream.flatMap(edge => [edge.id ?? `${edge.source}->${edge.target}`, edge.source, edge.target])))}>Focus downstream</Button>
          <Button small icon={IconNames.CROSS} onClick={onClearSelection}>Clear selection</Button>
        </div>
      </div>
    );
  }
  if (edge) {
    const edgeId = edge.id ?? `${edge.source}->${edge.target}`;
    return (
      <div className="flow-tool-stack">
        <MetricLine label="Edge" value={`${edge.source} -> ${edge.target}`} />
        <MetricLine label="Status" value={String(edge.status ?? "unknown").toUpperCase()} />
        <MetricLine label="Route" value={edge.steering?.route_name ?? edge.label ?? "Unavailable"} />
        <MetricLine label="Rate" value={formatMetric(edge.metrics?.rate_per_sec)} />
        <MetricLine label="Count" value={formatMetric(edge.metrics?.total)} />
        <div className="flow-tool-actions">
          <Button small icon={IconNames.FLOW_LINEAR} onClick={() => onFocusIds(new Set([edgeId, edge.source, edge.target]))}>Focus path</Button>
          <Button small icon={IconNames.CROSS} onClick={onClearSelection}>Clear selection</Button>
        </div>
      </div>
    );
  }
  return (
    <div className="flow-tool-stack">
      <p className="muted">Selected item is no longer present in the latest graph data.</p>
      <Button small icon={IconNames.CROSS} onClick={onClearSelection}>Clear selection</Button>
    </div>
  );
}

function HistogramTool({ graph }: { graph: FlowGraphPayload }): JSX.Element {
  const statuses = countByStatus(graph);
  const layers = countByLayer(graph);
  const total = Math.max(1, (graph.nodes ?? []).length);
  if ((graph.nodes ?? []).length === 0) {
    return <p className="muted">No histogram data available.</p>;
  }
  return (
    <div className="flow-tool-stack">
      <strong>Status</strong>
      {STATUS_ORDER.map((status) => (
        <CompactBar key={status} label={status.toUpperCase()} value={statuses.get(status) ?? 0} max={total} />
      ))}
      <Divider />
      <strong>Layers</strong>
      {Array.from(layers.entries()).map(([layer, count]) => (
        <CompactBar key={layer} label={titleCase(layer)} value={count} max={total} />
      ))}
    </div>
  );
}

function InfoTool({ mode }: { mode: string }): JSX.Element {
  return (
    <div className="flow-tool-stack">
      <strong>{mode}</strong>
      <p className="muted">{modeDescription(mode)}</p>
      <p className="muted">Read-only view. Metrics are observational only.</p>
      <p className="muted">This UI does not ACK, NAK, replay, restart, mutate configuration, or mutate destinations.</p>
      <div className="flow-mini-legend">
        {STATUS_ORDER.map((status) => (
          <Tag key={status} minimal intent={intentForStatus(status)}>{status.toUpperCase()}</Tag>
        ))}
      </div>
    </div>
  );
}

function CompactBar({ label, value, max }: { label: string; value: number; max: number }): JSX.Element {
  const width = `${Math.max(3, Math.min(100, (value / max) * 100))}%`;
  return (
    <div className="flow-compact-bar">
      <span>{label}</span>
      <div className="flow-compact-bar-track">
        <div className="flow-compact-bar-value" style={{ width }} />
      </div>
      <strong>{value}</strong>
    </div>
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
  const allNodes = graph.nodes ?? [];
  const query = options.search.trim().toLowerCase();
  const hasFocus = options.focusedIds.size > 0;
  const nextLayerOrdinal = new Map<string, number>();
  return allNodes.map((node, index) => {
    const layer = node.layer ?? layerForNode(node);
    const layerIndex = Math.max(0, LAYER_ORDER.indexOf(layer));
    const status = normalizeStatus(node.status);
    const layerOrdinal = nextLayerOrdinal.get(layer) ?? 0;
    nextLayerOrdinal.set(layer, layerOrdinal + 1);
    const highlighted =
      node.id === options.selectedId ||
      options.focusedIds.has(node.id) ||
      (options.selectedStatus !== "all" && status === options.selectedStatus) ||
      Boolean(query && nodeSearchText(node).includes(query));
    const dimmed =
      options.hiddenLayers.has(layer) ||
      (options.selectedStatus !== "all" && status !== options.selectedStatus && !highlighted) ||
      (hasFocus && !options.focusedIds.has(node.id) && !highlighted) ||
      (options.mode === "Failure / DLQ Path" &&
        normalizeStatus(node.status) === "healthy" &&
        !node.id.toLowerCase().includes("dlq") &&
        !highlighted);
    return {
      id: node.id,
      type: "operational",
      position: { x: layerIndex * 340, y: layerOrdinal * 164 + (index % 2) * 18 },
      dragHandle: ".flow-node-drag-handle",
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
    hiddenLayers: Set<string>;
    focusedIds: Set<string>;
    mode: string;
    selectedId: string | null;
    selectedStatus: string;
    showEdgeLabels: boolean;
  }
): OperationalFlowEdge[] {
  const nodeById = new Map((graph.nodes ?? []).map((node) => [node.id, node]));
  const visibleNodeIds = new Set(nodeById.keys());
  const hasFocus = options.focusedIds.size > 0;
  return (graph.edges ?? [])
    .filter((edge) => visibleNodeIds.has(edge.source) && visibleNodeIds.has(edge.target))
    .map((edge) => {
      const id = edge.id ?? `${edge.source}->${edge.target}`;
      const type = edgeType(edge);
      const status = normalizeStatus(edge.status);
      const sourceLayer = nodeById.get(edge.source)?.layer ?? "";
      const targetLayer = nodeById.get(edge.target)?.layer ?? "";
      const sourceStatus = normalizeStatus(nodeById.get(edge.source)?.status);
      const targetStatus = normalizeStatus(nodeById.get(edge.target)?.status);
      const statusMatches =
        options.selectedStatus === "all" ||
        status === options.selectedStatus ||
        sourceStatus === options.selectedStatus ||
        targetStatus === options.selectedStatus;
      const selected = id === options.selectedId;
      const dlqHighSignal = type === "dlq" || (edge.metrics?.dlq ?? 0) > 0;
      const dimmed =
        options.hiddenLayers.has(sourceLayer) ||
        options.hiddenLayers.has(targetLayer) ||
        !statusMatches ||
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
          animateTraffic: options.animateTraffic && Boolean(edge.animated) && edgeHasActiveTraffic(edge),
          dimmed,
          showLabel: selected || dlqHighSignal || (options.showEdgeLabels && !dimmed)
        }
      };
    });
}

function edgeHasActiveTraffic(edge: FlowEdgePayload): boolean {
  const rate = Number(edge.metrics?.rate_per_sec ?? 0);
  if (Number.isFinite(rate) && rate > 0) {
    return true;
  }
  const total = Number(edge.metrics?.total ?? 0);
  return Number.isFinite(total) && total > 0 && Boolean(edge.animated);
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
      "elk.edgeRouting": "SPLINES",
      "elk.layered.nodePlacement.strategy": "NETWORK_SIMPLEX",
      "elk.layered.spacing.nodeNodeBetweenLayers": "280",
      "elk.layered.spacing.edgeEdgeBetweenLayers": "44",
      "elk.layered.spacing.edgeNodeBetweenLayers": "84",
      "elk.spacing.nodeNode": "120"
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

function layoutSignatureFor(graph: FlowGraphPayload, compactNodes: boolean): string {
  const nodeSignature = (graph.nodes ?? [])
    .map((node) =>
      [
        node.id,
        node.type ?? node.kind ?? "stage",
        node.layer ?? layerForNode(node),
        compactNodes ? "compact" : "expanded"
      ].join(":")
    )
    .sort()
    .join("|");
  const edgeSignature = (graph.edges ?? [])
    .map((edge) => [edge.id ?? `${edge.source}->${edge.target}`, edge.source, edge.target, edgeType(edge)].join(":"))
    .sort()
    .join("|");
  return `${graph.schema ?? "flow_graph"}::nodes=${nodeSignature}::edges=${edgeSignature}`;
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

function nodeInspectorPayload(node: FlowNodePayload, graph: FlowGraphPayload): FlowInspectorPayload {
  return {
    inspector_type: "flow-node",
    node,
    upstream: (graph.edges ?? []).filter((edge) => edge.target === node.id),
    downstream: (graph.edges ?? []).filter((edge) => edge.source === node.id)
  };
}

function edgeInspectorPayload(edge: FlowEdgePayload, graph: FlowGraphPayload): FlowInspectorPayload {
  return {
    inspector_type: "flow-edge",
    edge,
    source: (graph.nodes ?? []).find((node) => node.id === edge.source),
    target: (graph.nodes ?? []).find((node) => node.id === edge.target)
  };
}

function findEdge(graph: FlowGraphPayload, id: string): FlowEdgePayload | undefined {
  return (graph.edges ?? []).find((edge) => (edge.id ?? `${edge.source}->${edge.target}`) === id);
}

function applyKnownPositions(
  nodes: OperationalFlowNode[],
  autoPositions: Record<string, NodePosition>,
  manualPositions: Record<string, NodePosition>
): OperationalFlowNode[] {
  return nodes.map((node) => {
    const position = manualPositions[node.id] ?? autoPositions[node.id];
    return position ? { ...node, position } : node;
  });
}

function positionsFromNodes(nodes: OperationalFlowNode[]): Record<string, NodePosition> {
  return Object.fromEntries(nodes.map((node) => [node.id, node.position]));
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

function nodeSearchText(node: FlowNodePayload): string {
  return [node.id, node.label, node.subtitle, node.type, node.kind, node.layer, node.status]
    .filter(Boolean)
    .join(" ")
    .toLowerCase();
}

function edgeSearchText(edge: FlowEdgePayload): string {
  return [
    edge.id,
    edge.source,
    edge.target,
    edge.type,
    edge.label,
    edge.status,
    edge.steering?.summary,
    edge.steering?.route_name,
    edge.steering?.sink_name
  ]
    .filter(Boolean)
    .join(" ")
    .toLowerCase();
}

function searchGraph(
  graph: FlowGraphPayload,
  query: string
): Array<
  | { kind: "node"; id: string; label: string; node: FlowNodePayload }
  | { kind: "edge"; id: string; label: string; edge: FlowEdgePayload }
> {
  const needle = query.trim().toLowerCase();
  if (!needle) {
    return [
      ...(graph.nodes ?? []).slice(0, 6).map((node) => ({
        kind: "node" as const,
        id: node.id,
        label: node.label,
        node
      })),
      ...(graph.edges ?? []).slice(0, 4).map((edge) => ({
        kind: "edge" as const,
        id: edge.id ?? `${edge.source}->${edge.target}`,
        label: edgeResultLabel(edge),
        edge
      }))
    ];
  }
  return [
    ...(graph.nodes ?? [])
      .filter((node) => nodeSearchText(node).includes(needle))
      .map((node) => ({ kind: "node" as const, id: node.id, label: node.label, node })),
    ...(graph.edges ?? [])
      .filter((edge) => edgeSearchText(edge).includes(needle))
      .map((edge) => ({
        kind: "edge" as const,
        id: edge.id ?? `${edge.source}->${edge.target}`,
        label: edgeResultLabel(edge),
        edge
      }))
  ];
}

function edgeResultLabel(edge: FlowEdgePayload): string {
  const label = edge.label ?? edge.steering?.summary ?? "edge";
  return `${label} (${edge.source} -> ${edge.target})`;
}

function countByStatus(graph: FlowGraphPayload): Map<FlowStatus, number> {
  const counts = new Map<FlowStatus, number>();
  for (const node of graph.nodes ?? []) {
    const status = normalizeStatus(node.status);
    counts.set(status, (counts.get(status) ?? 0) + 1);
  }
  return counts;
}

function countByLayer(graph: FlowGraphPayload): Map<string, number> {
  const counts = new Map<string, number>();
  for (const node of graph.nodes ?? []) {
    const layer = node.layer ?? layerForNode(node);
    counts.set(layer, (counts.get(layer) ?? 0) + 1);
  }
  return counts;
}

function modeDescription(mode: string): string {
  if (mode === "Runtime Health") return "Emphasizes health, stale data, and safe aggregate counters.";
  if (mode === "Failure / DLQ Path") return "Highlights retries, failures, and dead-letter paths without replay controls.";
  if (mode === "Security / Custody Path") return "Emphasizes authenticity, policy, labels, custody, and encryption stages.";
  if (mode === "Fanout / Routing View") return "Emphasizes route selectors, fanout branches, sink branches, and steering metadata.";
  if (mode === "Observability View") return "Shows metrics and observability paths. Observability success is not delivery success.";
  return "Shows the full left-to-right logical pipeline.";
}

function titleCase(value: string): string {
  return value
    .split(/[-_ ]+/)
    .filter(Boolean)
    .map((part) => `${part.charAt(0).toUpperCase()}${part.slice(1)}`)
    .join(" ");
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

function useLocalStorageBoolean(
  key: string,
  defaultValue: boolean
): [boolean, (value: boolean | ((previous: boolean) => boolean)) => void] {
  const [value, setValue] = useState(() => {
    try {
      const stored = window.localStorage.getItem(key);
      return stored === null ? defaultValue : stored === "true";
    } catch {
      return defaultValue;
    }
  });
  const updateValue = useCallback(
    (nextValue: boolean | ((previous: boolean) => boolean)) => {
      setValue((previous) => {
        const resolved = typeof nextValue === "function" ? nextValue(previous) : nextValue;
        try {
          window.localStorage.setItem(key, String(resolved));
        } catch {
          // Local preference persistence is optional; the UI still works without it.
        }
        return resolved;
      });
    },
    [key]
  );
  return [value, updateValue];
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
