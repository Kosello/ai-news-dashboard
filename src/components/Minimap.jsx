import { useEffect, useRef } from 'react'
import { CATEGORIES, EDGES, NODES, nodeById } from '../data/nodes'
import { useStore } from '../store'

export function Minimap() {
  const showMinimap = useStore((state) => state.showMinimap)
  const cameraPosition = useStore((state) => state.cameraPosition)
  const searchCategory = useStore((state) => state.searchCategory)
  const searchQuery = useStore((state) => state.searchQuery)
  const canvasRef = useRef(null)

  useEffect(() => {
    if (!showMinimap || !canvasRef.current) return
    const canvas = canvasRef.current
    const context = canvas.getContext('2d')
    const width = canvas.width
    const height = canvas.height
    const project = (position) => [width / 2 + position[0] * 7.4, height / 2 - position[2] * 4.15]

    context.clearRect(0, 0, width, height)

    const gradient = context.createRadialGradient(width / 2, height / 2, 4, width / 2, height / 2, width * 0.62)
    gradient.addColorStop(0, 'rgba(45, 65, 120, 0.16)')
    gradient.addColorStop(1, 'rgba(2, 4, 14, 0)')
    context.fillStyle = gradient
    context.fillRect(0, 0, width, height)

    context.strokeStyle = 'rgba(105, 130, 220, 0.15)'
    context.lineWidth = 0.7
    EDGES.forEach(([fromId, toId]) => {
      const from = nodeById(fromId)
      const to = nodeById(toId)
      if (!from || !to) return
      const [x1, y1] = project(from.position)
      const [x2, y2] = project(to.position)
      context.beginPath()
      context.moveTo(x1, y1)
      context.lineTo(x2, y2)
      context.stroke()
    })

    const query = searchQuery.trim().toLowerCase()
    NODES.forEach((node) => {
      const [x, y] = project(node.position)
      const color = CATEGORIES[node.category].color
      const matchesCategory = !searchCategory || node.category === searchCategory
      const matchesQuery = !query || `${node.title} ${node.summary} ${node.source}`.toLowerCase().includes(query)
      const active = matchesCategory && matchesQuery
      context.save()
      context.globalAlpha = active ? 0.95 : 0.15
      context.shadowColor = color
      context.shadowBlur = active ? 8 : 0
      context.beginPath()
      context.arc(x, y, node.importance >= 0.9 ? 3.6 : 2.7, 0, Math.PI * 2)
      context.fillStyle = color
      context.fill()
      context.restore()
    })

    const [cameraX, cameraY] = project(cameraPosition)
    const clampedX = Math.max(7, Math.min(width - 7, cameraX))
    const clampedY = Math.max(7, Math.min(height - 7, cameraY))
    context.save()
    context.translate(clampedX, clampedY)
    context.fillStyle = '#dff7ff'
    context.shadowColor = '#7dd3fc'
    context.shadowBlur = 10
    context.beginPath()
    context.moveTo(0, -5)
    context.lineTo(4, 4)
    context.lineTo(0, 2)
    context.lineTo(-4, 4)
    context.closePath()
    context.fill()
    context.restore()
  }, [cameraPosition, searchCategory, searchQuery, showMinimap])

  if (!showMinimap) return null

  return (
    <aside className="minimap">
      <div className="minimap-header"><span>FIELD MAP</span><small>LIVE POSE</small></div>
      <canvas ref={canvasRef} width={196} height={132} />
      <div className="minimap-corners"><i /><i /><i /><i /></div>
    </aside>
  )
}
