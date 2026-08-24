import { useMemo, useRef } from 'react'
import { Html } from '@react-three/drei'
import { useFrame } from '@react-three/fiber'
import * as THREE from 'three'
import { CATEGORIES, nodeById } from '../data/nodes'
import { nebulaFragment, nebulaVertex } from '../shaders/nebula'
import { useStore } from '../store'

function nodeTier(node) {
  if (node.importance >= 0.9) return 'priority'
  if (node.importance < 0.7) return 'memory'
  return 'active'
}

function NodeAura({ node, color, isHovered }) {
  const auraRef = useRef()
  const ringRef = useRef()

  useFrame((state) => {
    const t = state.clock.elapsedTime
    if (auraRef.current) {
      const pulse = 1 + Math.sin(t * 1.15 + node.position[0]) * 0.13
      auraRef.current.scale.setScalar(pulse * (isHovered ? 1.35 : 1))
    }
    if (ringRef.current) {
      ringRef.current.rotation.z = t * 0.18 + node.position[2]
      ringRef.current.rotation.x = Math.sin(t * 0.12 + node.position[0]) * 0.35
    }
  })

  return (
    <group position={[0, 0, 0.08]}>
      <mesh ref={auraRef}>
        <sphereGeometry args={[0.17 + node.importance * 0.08, 16, 16]} />
        <meshBasicMaterial
          color={color}
          transparent
          opacity={isHovered ? 0.72 : 0.38}
          depthWrite={false}
          blending={THREE.AdditiveBlending}
          toneMapped={false}
        />
      </mesh>
      <mesh ref={ringRef} rotation={[1.1, 0.4, 0]}>
        <torusGeometry args={[0.36 + node.importance * 0.13, 0.009, 5, 64]} />
        <meshBasicMaterial
          color={color}
          transparent
          opacity={isHovered ? 0.78 : 0.23}
          depthWrite={false}
          blending={THREE.AdditiveBlending}
          toneMapped={false}
        />
      </mesh>
    </group>
  )
}

export function NodeCard({ node }) {
  const groupRef = useRef()
  const {
    focusedNodeId,
    hoveredNodeId,
    setHovered,
    focusNode,
    searchQuery,
    searchCategory,
  } = useStore()
  const category = CATEGORIES[node.category]
  const isFocused = focusedNodeId === node.id
  const isHovered = hoveredNodeId === node.id
  const tier = nodeTier(node)

  const query = searchQuery.trim().toLowerCase()
  const matchesQuery = !query || `${node.title} ${node.summary} ${node.source}`.toLowerCase().includes(query)
  const matchesCategory = !searchCategory || searchCategory === 'all' || node.category === searchCategory
  const searchActive = query.length > 0 || (searchCategory && searchCategory !== 'all')
  const dimmed = searchActive && !(matchesQuery && matchesCategory)

  useFrame((state) => {
    if (!groupRef.current) return
    const t = state.clock.elapsedTime
    const [x, y, z] = node.position
    const drift = tier === 'memory' ? 0.11 : 0.18
    groupRef.current.position.set(
      x + Math.sin(t * 0.31 + z) * drift,
      y + Math.cos(t * 0.27 + x) * drift,
      z + Math.sin(t * 0.22 + y) * drift * 0.8,
    )

    const baseScale = tier === 'priority' ? 1.1 : tier === 'memory' ? 0.8 : 0.94
    const targetScale = isFocused ? 0.001 : isHovered ? baseScale * 1.14 : baseScale
    const scale = THREE.MathUtils.lerp(groupRef.current.scale.x, targetScale, 0.12)
    groupRef.current.scale.setScalar(scale)
  })

  return (
    <group ref={groupRef} position={node.position}>
      <NodeAura node={node} color={category.color} isHovered={isHovered} />
      <Html center distanceFactor={7.2} zIndexRange={[12, 1]} style={{ pointerEvents: 'auto' }}>
        <button
          type="button"
          aria-label={`Open ${node.title}`}
          className={`node-card node-card--${tier} cat-${node.category} ${isHovered ? 'hovered' : ''} ${dimmed ? 'dimmed' : ''}`}
          style={{
            '--cat-color': category.color,
            borderColor: `${category.color}88`,
            boxShadow: `0 0 ${isHovered ? 42 : 22}px ${category.color}${isHovered ? '66' : '33'}`,
          }}
          onPointerEnter={() => setHovered(node.id)}
          onPointerLeave={() => setHovered(null)}
          onFocus={() => setHovered(node.id)}
          onBlur={() => setHovered(null)}
          onKeyDown={(event) => {
            if (event.key === 'Enter' || event.key === ' ') {
              event.preventDefault()
              focusNode(node.id)
            }
          }}
          onClick={(event) => {
            event.stopPropagation()
            focusNode(node.id)
          }}
        >
          <div className="node-thumb" style={{ backgroundImage: `url(${node.thumbnail})` }}>
            <div className="node-thumb-scrim" />
            <span className="node-tier">{tier === 'priority' ? 'PRIORITY' : tier === 'memory' ? 'MEMORY' : 'ACTIVE'}</span>
            <span className="node-source-count">{node.sources.length} sources</span>
          </div>
          <div className="node-body">
            <div className="node-kicker">
              <span style={{ color: category.color }}>{category.label}</span>
              <span>{Math.round(node.importance * 100)} signal</span>
            </div>
            <h2 className="node-title">{node.title}</h2>
            <div className="node-summary-peek">{node.summary}</div>
            <div className="node-meta">
              <span className="node-source">{node.source}</span>
              <span className="node-time"><i />{node.timeAgo}</span>
            </div>
          </div>
          <div className="node-glow" />
        </button>
      </Html>
    </group>
  )
}

export function Edges({ edges }) {
  const baseRef = useRef()
  const activeRef = useRef()
  const hoveredNodeId = useStore((state) => state.hoveredNodeId)
  const showEdges = useStore((state) => state.showEdges)

  const { positions, colors } = useMemo(() => {
    const pos = []
    const col = []
    edges.forEach(([fromId, toId]) => {
      const from = nodeById(fromId)
      const to = nodeById(toId)
      if (!from || !to) return
      pos.push(...from.position, ...to.position)
      const fromColor = new THREE.Color(CATEGORIES[from.category].color)
      const toColor = new THREE.Color(CATEGORIES[to.category].color)
      col.push(fromColor.r, fromColor.g, fromColor.b, toColor.r, toColor.g, toColor.b)
    })
    return { positions: new Float32Array(pos), colors: new Float32Array(col) }
  }, [edges])

  const activeGeometry = useMemo(() => {
    if (!hoveredNodeId) return null
    const pos = []
    const col = []
    edges.forEach(([fromId, toId]) => {
      if (fromId !== hoveredNodeId && toId !== hoveredNodeId) return
      const from = nodeById(fromId)
      const to = nodeById(toId)
      if (!from || !to) return
      pos.push(...from.position, ...to.position)
      const color = new THREE.Color(CATEGORIES[nodeById(hoveredNodeId).category].color)
      col.push(color.r, color.g, color.b, color.r, color.g, color.b)
    })
    return { positions: new Float32Array(pos), colors: new Float32Array(col) }
  }, [edges, hoveredNodeId])

  useFrame(() => {
    if (baseRef.current) {
      const target = showEdges ? (hoveredNodeId ? 0.1 : 0.21) : 0
      baseRef.current.material.opacity = THREE.MathUtils.lerp(baseRef.current.material.opacity, target, 0.12)
    }
    if (activeRef.current) {
      const target = showEdges && hoveredNodeId ? 0.95 : 0
      activeRef.current.material.opacity = THREE.MathUtils.lerp(activeRef.current.material.opacity, target, 0.16)
    }
  })

  return (
    <group>
      <lineSegments ref={baseRef}>
        <bufferGeometry>
          <bufferAttribute attach="attributes-position" args={[positions, 3]} />
          <bufferAttribute attach="attributes-color" args={[colors, 3]} />
        </bufferGeometry>
        <lineBasicMaterial vertexColors transparent opacity={0.21} depthWrite={false} blending={THREE.AdditiveBlending} />
      </lineSegments>
      {activeGeometry && activeGeometry.positions.length > 0 && (
        <lineSegments ref={activeRef}>
          <bufferGeometry>
            <bufferAttribute attach="attributes-position" args={[activeGeometry.positions, 3]} />
            <bufferAttribute attach="attributes-color" args={[activeGeometry.colors, 3]} />
          </bufferGeometry>
          <lineBasicMaterial vertexColors transparent opacity={0.95} depthWrite={false} blending={THREE.AdditiveBlending} toneMapped={false} />
        </lineSegments>
      )}
    </group>
  )
}

export function TrendBubbles({ trends }) {
  const groupRef = useRef()
  const focusNode = useStore((state) => state.focusNode)

  useFrame((state) => {
    if (!groupRef.current) return
    const t = state.clock.elapsedTime
    groupRef.current.children.forEach((child, index) => {
      const base = child.userData.base
      child.position.set(
        base[0] + Math.sin(t * 0.23 + index * 2.1) * 0.48,
        base[1] + Math.cos(t * 0.19 + index * 1.7) * 0.48,
        base[2] + Math.sin(t * 0.17 + index) * 0.34,
      )
      child.rotation.y = t * (index % 2 ? -0.12 : 0.1)
      const scale = 1 + Math.sin(t * 0.68 + index * 2.5) * 0.055
      child.scale.setScalar(scale)
    })
  })

  return (
    <group ref={groupRef}>
      {trends.map((trend, index) => {
        const base = [6 - index * 4.5, 3.2 - index * 0.8, -4 - index * 2]
        return (
          <group key={trend.id} userData={{ base }}>
            <mesh onClick={(event) => { event.stopPropagation(); focusNode(trend.nodeIds[0]) }}>
              <sphereGeometry args={[trend.size, 32, 24]} />
              <meshBasicMaterial color="#7dd3fc" transparent opacity={0.055} depthWrite={false} blending={THREE.AdditiveBlending} />
            </mesh>
            <mesh rotation={[Math.PI / 2.3, 0, 0]}>
              <torusGeometry args={[trend.size * 1.06, 0.018, 5, 96]} />
              <meshBasicMaterial color="#a5f3fc" transparent opacity={0.32} depthWrite={false} toneMapped={false} />
            </mesh>
            <mesh>
              <sphereGeometry args={[trend.size * 0.5, 20, 16]} />
              <meshBasicMaterial color="#a5f3fc" transparent opacity={0.17} depthWrite={false} blending={THREE.AdditiveBlending} />
            </mesh>
            <Html center distanceFactor={12} zIndexRange={[20, 10]} style={{ pointerEvents: 'none' }}>
              <div className="trend-bubble">
                <span className="trend-dot" />
                <span>{trend.label}</span>
                <small>{trend.nodeIds.length} linked</small>
              </div>
            </Html>
          </group>
        )
      })}
    </group>
  )
}

export function Nebula() {
  const meshRef = useRef()
  const materialRef = useRef()

  useFrame((state) => {
    if (!meshRef.current || !materialRef.current) return
    meshRef.current.position.copy(state.camera.position)
    meshRef.current.quaternion.copy(state.camera.quaternion)
    meshRef.current.translateZ(-42)
    materialRef.current.uniforms.uTime.value = state.clock.elapsedTime
    materialRef.current.uniforms.uResolution.value.set(state.size.width, state.size.height)
  })

  return (
    <mesh ref={meshRef} frustumCulled={false} renderOrder={-10}>
      <planeGeometry args={[112, 72]} />
      <shaderMaterial
        ref={materialRef}
        vertexShader={nebulaVertex}
        fragmentShader={nebulaFragment}
        uniforms={{
          uTime: { value: 0 },
          uResolution: { value: new THREE.Vector2(window.innerWidth, window.innerHeight) },
        }}
        depthWrite={false}
        depthTest={false}
      />
    </mesh>
  )
}
