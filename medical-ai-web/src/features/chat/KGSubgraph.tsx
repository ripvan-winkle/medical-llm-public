/**
 * V2.3 KG 子图可视化
 * 用 React + SVG 自绘有向小图，替换原 KGHitStrip 的 Tag 文本展示。
 * 不引入额外图库依赖（节点通常 < 10，SVG 自绘足够）。
 */
import { useCallback, useMemo, useRef, useState } from 'react'
import type { KGCitation, KGEntity } from '@/shared/api/types'

interface KGSubgraphProps {
  kgUsed?: boolean
  kgCitations?: KGCitation[]
  kgHits?: KGEntity[]
}

const W = 520
const H = 210
const NODE_R = 24

/** 将 N 个节点均匀排列在椭圆上 */
function ellipseLayout(
  names: string[],
  cx: number,
  cy: number,
  rx: number,
  ry: number,
): Record<string, { x: number; y: number }> {
  const pos: Record<string, { x: number; y: number }> = {}
  names.forEach((name, i) => {
    const angle = (2 * Math.PI * i) / names.length - Math.PI / 2
    pos[name] = {
      x: cx + rx * Math.cos(angle),
      y: cy + ry * Math.sin(angle),
    }
  })
  return pos
}

/** 截断过长节点名 */
function truncate(name: string, max = 6): string {
  return name.length > max ? name.slice(0, max) + '…' : name
}

/** 计算边端点（从圆心偏移 NODE_R，避免箭头被节点遮挡） */
function edgeEndpoints(
  sx: number, sy: number, tx: number, ty: number,
): { x1: number; y1: number; x2: number; y2: number } {
  const dx = tx - sx
  const dy = ty - sy
  const dist = Math.sqrt(dx * dx + dy * dy) || 1
  const ux = dx / dist
  const uy = dy / dist
  const gap = NODE_R + 3
  return {
    x1: sx + ux * gap,
    y1: sy + uy * gap,
    x2: tx - ux * (gap + 6), // 6px for arrowhead
    y2: ty - uy * (gap + 6),
  }
}

export function KGSubgraph({ kgUsed, kgCitations, kgHits }: KGSubgraphProps) {
  const svgRef = useRef<SVGSVGElement>(null)
  const [nodePos, setNodePos] = useState<Record<string, { x: number; y: number }>>({})
  const draggingRef = useRef<{ name: string; ox: number; oy: number } | null>(null)

  // ── 图数据推导（useMemo 确保 Hook 顺序稳定） ─────────────────────────────
  const { edges, nodeNames, positions } = useMemo(() => {
    const capped = (kgCitations ?? []).slice(0, 12)
    const edgeSet = new Set<string>()
    const dedupedEdges = capped.filter((c) => {
      const key = `${c.head}||${c.rel}||${c.tail}`
      if (edgeSet.has(key)) return false
      edgeSet.add(key)
      return true
    })
    const nodeSet = new Set<string>()
    dedupedEdges.forEach((e) => { nodeSet.add(e.head); nodeSet.add(e.tail) })
    ;(kgHits ?? []).forEach((h) => nodeSet.add(h.name))
    const names = [...nodeSet].slice(0, 14)
    const initial = ellipseLayout(names, W / 2, H / 2, W / 2 - NODE_R - 12, H / 2 - NODE_R - 10)
    const pos: Record<string, { x: number; y: number }> = {}
    names.forEach((name) => {
      pos[name] = nodePos[name] ?? initial[name] ?? { x: W / 2, y: H / 2 }
    })
    return { edges: dedupedEdges, nodeNames: names, positions: pos }
  }, [kgCitations, kgHits, nodePos])

  // ── 拖拽处理（Hooks 必须在 early return 之前） ────────────────────────────
  const getSVGPoint = useCallback((ev: React.MouseEvent<SVGSVGElement>): { x: number; y: number } => {
    const svg = svgRef.current
    if (!svg) return { x: 0, y: 0 }
    const rect = svg.getBoundingClientRect()
    const scaleX = W / rect.width
    const scaleY = H / rect.height
    return {
      x: (ev.clientX - rect.left) * scaleX,
      y: (ev.clientY - rect.top) * scaleY,
    }
  }, [])

  const handleMouseDown = useCallback(
    (name: string, ev: React.MouseEvent) => {
      ev.preventDefault()
      ev.stopPropagation()
      const pt = getSVGPoint(ev as unknown as React.MouseEvent<SVGSVGElement>)
      draggingRef.current = {
        name,
        ox: pt.x - (positions[name]?.x ?? 0),
        oy: pt.y - (positions[name]?.y ?? 0),
      }
    },
    [positions, getSVGPoint],
  )

  const handleMouseMove = useCallback(
    (ev: React.MouseEvent<SVGSVGElement>) => {
      if (!draggingRef.current) return
      const pt = getSVGPoint(ev)
      const { name, ox, oy } = draggingRef.current
      setNodePos((prev) => ({
        ...prev,
        [name]: {
          x: Math.max(NODE_R, Math.min(W - NODE_R, pt.x - ox)),
          y: Math.max(NODE_R, Math.min(H - NODE_R, pt.y - oy)),
        },
      }))
    },
    [getSVGPoint],
  )

  const handleMouseUp = useCallback(() => {
    draggingRef.current = null
  }, [])

  // ── Early return after all Hooks ─────────────────────────────────────────
  if (!kgUsed || (!kgCitations?.length && !kgHits?.length)) return null

  return (
    <div className="kg-subgraph-container">
      <div className="kg-subgraph-title">
        知识图谱命中 · {nodeNames.length} 节点 · {edges.length} 关系
      </div>
      <svg
        ref={svgRef}
        className="kg-subgraph-svg"
        viewBox={`0 0 ${W} ${H}`}
        onMouseMove={handleMouseMove}
        onMouseUp={handleMouseUp}
        onMouseLeave={handleMouseUp}
        style={{ width: '100%', height: H, display: 'block', cursor: 'default' }}
      >
        <defs>
          <marker
            id="kg-arrow"
            markerWidth="7"
            markerHeight="7"
            refX="6"
            refY="3.5"
            orient="auto"
          >
            <polygon points="0 0, 7 3.5, 0 7" fill="#1677ff" opacity={0.7} />
          </marker>
        </defs>

        {/* 边 */}
        {edges.map((e, i) => {
          const s = positions[e.head]
          const t = positions[e.tail]
          if (!s || !t) return null
          const same = e.head === e.tail
          if (same) return null // 自环暂不绘制
          const { x1, y1, x2, y2 } = edgeEndpoints(s.x, s.y, t.x, t.y)
          const mx = (x1 + x2) / 2
          const my = (y1 + y2) / 2
          return (
            <g key={i}>
              <line
                x1={x1} y1={y1} x2={x2} y2={y2}
                stroke="#1677ff"
                strokeWidth={1.5}
                opacity={0.5}
                markerEnd="url(#kg-arrow)"
              />
              <text
                x={mx} y={my - 5}
                fontSize={10}
                fill="#595959"
                textAnchor="middle"
                style={{ pointerEvents: 'none', userSelect: 'none' }}
              >
                {truncate(e.rel, 8)}
              </text>
            </g>
          )
        })}

        {/* 节点 */}
        {nodeNames.map((name) => {
          const p = positions[name]
          if (!p) return null
          return (
            <g
              key={name}
              onMouseDown={(ev) => handleMouseDown(name, ev)}
              style={{ cursor: 'grab' }}
            >
              <title>{name}</title>
              <circle cx={p.x} cy={p.y} r={NODE_R} fill="#e6f4ff" stroke="#1677ff" strokeWidth={1.5} />
              <text
                x={p.x} y={p.y}
                textAnchor="middle"
                dominantBaseline="middle"
                fontSize={11}
                fill="#003eb3"
                style={{ pointerEvents: 'none', userSelect: 'none' }}
              >
                {truncate(name)}
              </text>
            </g>
          )
        })}
      </svg>
    </div>
  )
}
