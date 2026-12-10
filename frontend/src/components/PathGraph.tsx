import { useMemo } from 'react'
import ReactFlow, { Background, Controls, MarkerType, type Edge, type Node } from 'reactflow'
import 'reactflow/dist/style.css'
import type { LearningPath } from '../api/types'

const NODE_TYPES = {}
const EDGE_TYPES = {}

const ROW_HEIGHT = 130
const TOP_PADDING = 60
const LEFT_X = 40
const RIGHT_X = 340
const NODE_WIDTH = 250

export default function PathGraph({ path }: { path: LearningPath | null }) {
  const { nodes, edges, canvasHeight } = useMemo(() => {
    if (!path || !path.steps) return { nodes: [] as Node[], edges: [] as Edge[], canvasHeight: 0 }

    const newNodes: Node[] = path.steps.map((step, i) => ({
      id: step.skill_id,
      position: { x: i % 2 === 0 ? LEFT_X : RIGHT_X, y: i * ROW_HEIGHT + TOP_PADDING },
      data: {
        label: (
          <div style={{ padding: '8px', textAlign: 'center' }}>
            <strong style={{ fontWeight: 600 }}>{step.order}. {step.skill_name}</strong>
            <div style={{ fontSize: '0.78rem', color: 'var(--text-muted)', marginTop: '4px', fontFamily: 'var(--font-mono)' }}>
              {step.estimated_weeks} weeks
            </div>
          </div>
        ),
      },
      style: {
        background: 'var(--panel-bg)', color: 'var(--text-main)', border: '1px solid var(--panel-border)',
        borderRadius: 'var(--radius-row)', width: NODE_WIDTH, boxShadow: 'var(--shadow-sm)',
      },
    }))

    const newEdges: Edge[] = []
    for (let i = 0; i < path.steps.length - 1; i++) {
      newEdges.push({
        id: `e-${path.steps[i].skill_id}-${path.steps[i + 1].skill_id}`,
        source: path.steps[i].skill_id,
        target: path.steps[i + 1].skill_id,
        style: { stroke: 'var(--text-faint)', strokeWidth: 1.5 },
        markerEnd: { type: MarkerType.ArrowClosed, color: 'var(--text-faint)' },
      })
    }

    // Sized to the content — fitView only needs to center it, never shrink
    // nodes below a readable size the way a fixed-height box forced it to.
    const canvasHeight = path.steps.length * ROW_HEIGHT + TOP_PADDING * 2

    return { nodes: newNodes, edges: newEdges, canvasHeight }
  }, [path])

  if (!path) return null

  return (
    <section className="path-graph">
      <div className="path-graph-head">
        <h2>Learning path map</h2>
        <span>{path.total_weeks} weeks</span>
      </div>
      {path.rationale && <p className="path-graph-note">{path.rationale}</p>}
      <div className="rf-canvas" style={{ width: '100%', height: `${canvasHeight}px` }}>
        <ReactFlow nodes={nodes} edges={edges} nodeTypes={NODE_TYPES} edgeTypes={EDGE_TYPES} fitView>
          <Background gap={20} />
          <Controls showInteractive={false} />
        </ReactFlow>
      </div>
    </section>
  )
}
