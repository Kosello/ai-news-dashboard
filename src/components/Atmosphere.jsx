import { useEffect, useMemo, useRef } from 'react'
import { Html } from '@react-three/drei'
import { useFrame } from '@react-three/fiber'
import * as THREE from 'three'
import { CATEGORIES, NODES, nodeById } from '../data/nodes'

function mulberry32(seed) {
  return function random() {
    let t = (seed += 0x6d2b79f5)
    t = Math.imul(t ^ (t >>> 15), t | 1)
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61)
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296
  }
}

export function NeuralDust() {
  const pointsRef = useRef()
  const { positions, colors } = useMemo(() => {
    const random = mulberry32(731)
    const count = 760
    const pos = new Float32Array(count * 3)
    const col = new Float32Array(count * 3)
    const palette = ['#342d78', '#285d9d', '#6b3fa0', '#143c72', '#447f9e']

    for (let i = 0; i < count; i += 1) {
      const radius = 7 + Math.pow(random(), 0.58) * 31
      const theta = random() * Math.PI * 2
      const phi = Math.acos(2 * random() - 1)
      pos[i * 3] = Math.sin(phi) * Math.cos(theta) * radius
      pos[i * 3 + 1] = Math.cos(phi) * radius * 0.52
      pos[i * 3 + 2] = Math.sin(phi) * Math.sin(theta) * radius - 5

      const color = new THREE.Color(palette[Math.floor(random() * palette.length)])
      const energy = 0.4 + random() * 0.6
      col[i * 3] = color.r * energy
      col[i * 3 + 1] = color.g * energy
      col[i * 3 + 2] = color.b * energy
    }

    return { positions: pos, colors: col }
  }, [])

  useFrame((state) => {
    if (!pointsRef.current) return
    const t = state.clock.elapsedTime
    pointsRef.current.rotation.y = t * 0.003
    pointsRef.current.rotation.z = Math.sin(t * 0.025) * 0.025
    pointsRef.current.position.y = Math.sin(t * 0.06) * 0.3
  })

  return (
    <points ref={pointsRef} frustumCulled={false}>
      <bufferGeometry>
        <bufferAttribute attach="attributes-position" args={[positions, 3]} />
        <bufferAttribute attach="attributes-color" args={[colors, 3]} />
      </bufferGeometry>
      <pointsMaterial
        size={0.075}
        vertexColors
        transparent
        opacity={0.46}
        sizeAttenuation
        depthWrite={false}
        blending={THREE.AdditiveBlending}
        toneMapped={false}
      />
    </points>
  )
}

export function ClusterFields() {
  const fields = useMemo(() => Object.entries(CATEGORIES).map(([key, category]) => {
    const nodes = NODES.filter((node) => node.category === key)
    const center = nodes.reduce(
      (acc, node) => acc.map((value, index) => value + node.position[index] / nodes.length),
      [0, 0, 0],
    )
    return { key, ...category, center, count: nodes.length }
  }), [])

  return (
    <group>
      {fields.map((field, index) => (
        <ClusterField key={field.key} field={field} index={index} />
      ))}
    </group>
  )
}

function ClusterField({ field, index }) {
  const groupRef = useRef()

  useFrame((state) => {
    if (!groupRef.current) return
    const t = state.clock.elapsedTime
    groupRef.current.rotation.y = t * (index % 2 ? -0.018 : 0.015) + index
    groupRef.current.rotation.x = Math.sin(t * 0.05 + index) * 0.08
    const pulse = 1 + Math.sin(t * 0.22 + index * 1.7) * 0.035
    groupRef.current.scale.setScalar(pulse)
  })

  return (
    <group ref={groupRef} position={field.center}>
      <mesh>
        <sphereGeometry args={[2.45, 28, 18]} />
        <meshBasicMaterial
          color={field.color}
          wireframe
          transparent
          opacity={0.028}
          depthWrite={false}
          blending={THREE.AdditiveBlending}
        />
      </mesh>
      <mesh rotation={[Math.PI / 2.7, 0.3, 0]}>
        <torusGeometry args={[2.72, 0.012, 5, 96]} />
        <meshBasicMaterial
          color={field.color}
          transparent
          opacity={0.19}
          depthWrite={false}
          blending={THREE.AdditiveBlending}
          toneMapped={false}
        />
      </mesh>
      <Html center position={[0, 2.9, 0]} distanceFactor={12} zIndexRange={[2, 0]} style={{ pointerEvents: 'none' }}>
        <div className="cluster-label" style={{ '--cat-color': field.color }}>
          <span>{field.label}</span>
          <small>{field.count} signals</small>
        </div>
      </Html>
    </group>
  )
}

export function SynapsePulses({ edges }) {
  const meshRef = useRef()
  const dummy = useMemo(() => new THREE.Object3D(), [])
  const pulses = useMemo(() => edges.map(([fromId, toId], index) => {
    const from = nodeById(fromId)
    const to = nodeById(toId)
    if (!from || !to) return null
    return {
      from: new THREE.Vector3(...from.position),
      to: new THREE.Vector3(...to.position),
      color: new THREE.Color(CATEGORIES[from.category].color),
      offset: ((index * 0.61803398875) % 1),
      speed: 0.045 + (index % 5) * 0.007,
    }
  }).filter(Boolean), [edges])

  useEffect(() => {
    if (!meshRef.current) return
    pulses.forEach((pulse, index) => meshRef.current.setColorAt(index, pulse.color))
    if (meshRef.current.instanceColor) meshRef.current.instanceColor.needsUpdate = true
  }, [pulses])

  useFrame((state) => {
    if (!meshRef.current) return
    const time = state.clock.elapsedTime

    pulses.forEach((pulse, index) => {
      const phase = (pulse.offset + time * pulse.speed) % 1
      dummy.position.lerpVectors(pulse.from, pulse.to, phase)
      dummy.position.y += Math.sin(phase * Math.PI) * 0.22
      const energy = Math.pow(Math.sin(phase * Math.PI), 0.7)
      const scale = 0.045 + energy * 0.075
      dummy.scale.setScalar(scale)
      dummy.updateMatrix()
      meshRef.current.setMatrixAt(index, dummy.matrix)
    })

    meshRef.current.instanceMatrix.needsUpdate = true
  })

  return (
    <instancedMesh ref={meshRef} args={[null, null, pulses.length]} frustumCulled={false}>
      <sphereGeometry args={[1, 8, 8]} />
      <meshBasicMaterial
        vertexColors
        transparent
        opacity={0.95}
        depthWrite={false}
        blending={THREE.AdditiveBlending}
        toneMapped={false}
      />
    </instancedMesh>
  )
}

export function CurationCore() {
  const coreRef = useRef()
  const shellRef = useRef()

  useFrame((state) => {
    const t = state.clock.elapsedTime
    if (coreRef.current) {
      coreRef.current.rotation.x = t * 0.055
      coreRef.current.rotation.y = -t * 0.075
      const scale = 1 + Math.sin(t * 0.7) * 0.06
      coreRef.current.scale.setScalar(scale)
    }
    if (shellRef.current) {
      shellRef.current.rotation.x = -t * 0.018
      shellRef.current.rotation.z = t * 0.026
    }
  })

  return (
    <group position={[0, 0.4, -1.5]}>
      <mesh ref={coreRef}>
        <icosahedronGeometry args={[0.62, 2]} />
        <meshBasicMaterial
          color="#8b5cf6"
          wireframe
          transparent
          opacity={0.34}
          depthWrite={false}
          blending={THREE.AdditiveBlending}
          toneMapped={false}
        />
      </mesh>
      <mesh ref={shellRef}>
        <icosahedronGeometry args={[0.92, 1]} />
        <meshBasicMaterial
          color="#38bdf8"
          wireframe
          transparent
          opacity={0.09}
          depthWrite={false}
          blending={THREE.AdditiveBlending}
          toneMapped={false}
        />
      </mesh>
      <mesh rotation={[Math.PI / 2, 0, 0]}>
        <torusGeometry args={[1.22, 0.009, 4, 120]} />
        <meshBasicMaterial color="#c084fc" transparent opacity={0.18} depthWrite={false} toneMapped={false} />
      </mesh>
      <Html center position={[0, -1.25, 0]} distanceFactor={11} zIndexRange={[3, 0]} style={{ pointerEvents: 'none' }}>
        <div className="core-label">
          <span>CURATION CORE</span>
          <small>DeepSeek V4 Flash · target brain</small>
        </div>
      </Html>
    </group>
  )
}
