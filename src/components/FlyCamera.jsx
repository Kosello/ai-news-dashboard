import { useCallback, useEffect, useRef } from 'react'
import { useFrame, useThree } from '@react-three/fiber'
import * as THREE from 'three'
import { NODES } from '../data/nodes'
import { useStore } from '../store'

const HOME_POSITION = new THREE.Vector3(0, 1.5, 14)
const HOME_TARGET = new THREE.Vector3(0, 0, -1.5)

function lookQuaternion(position, target) {
  const object = new THREE.Object3D()
  object.position.copy(position)
  object.lookAt(target)
  return object.quaternion.clone()
}

export function FlyCamera() {
  const { camera, gl } = useThree()
  const keys = useRef({})
  const yaw = useRef(0)
  const pitch = useRef(-0.1)
  const dragging = useRef(false)
  const lastMouse = useRef({ x: 0, y: 0 })
  const transition = useRef(null)
  const savedPose = useRef(null)
  const previousFocus = useRef(null)
  const lastPoseUpdate = useRef(0)

  const focusedNodeId = useStore((state) => state.focusedNodeId)
  const searchOpen = useStore((state) => state.searchOpen)
  const cameraHomeSignal = useStore((state) => state.cameraHomeSignal)
  const clearFocus = useStore((state) => state.clearFocus)
  const requestHome = useStore((state) => state.requestHome)
  const setCameraPosition = useStore((state) => state.setCameraPosition)

  const startTransition = useCallback((endPosition, endQuaternion, duration = 1.05, onComplete = null) => {
    transition.current = {
      startPosition: camera.position.clone(),
      startQuaternion: camera.quaternion.clone(),
      endPosition: endPosition.clone(),
      endQuaternion: endQuaternion.clone(),
      startedAt: performance.now(),
      duration,
      onComplete,
    }
  }, [camera])

  useEffect(() => {
    const onKeyDown = (event) => {
      keys.current[event.code] = true
      if (['Space', 'ArrowUp', 'ArrowDown', 'ArrowLeft', 'ArrowRight'].includes(event.code)) event.preventDefault()
      if (event.code === 'Escape' && focusedNodeId) clearFocus()
      if (event.code === 'KeyH') requestHome()
    }
    const onKeyUp = (event) => { keys.current[event.code] = false }
    window.addEventListener('keydown', onKeyDown)
    window.addEventListener('keyup', onKeyUp)
    return () => {
      window.removeEventListener('keydown', onKeyDown)
      window.removeEventListener('keyup', onKeyUp)
    }
  }, [clearFocus, focusedNodeId, requestHome])

  useEffect(() => {
    const element = gl.domElement
    const onPointerDown = (event) => {
      if (event.button !== 0 || focusedNodeId || searchOpen) return
      dragging.current = true
      lastMouse.current = { x: event.clientX, y: event.clientY }
      element.classList.add('is-dragging')
    }
    const onPointerMove = (event) => {
      if (!dragging.current) return
      const dx = event.clientX - lastMouse.current.x
      const dy = event.clientY - lastMouse.current.y
      lastMouse.current = { x: event.clientX, y: event.clientY }
      yaw.current -= dx * 0.0033
      pitch.current -= dy * 0.0033
      pitch.current = Math.max(-1.38, Math.min(1.38, pitch.current))
    }
    const onPointerUp = () => {
      dragging.current = false
      element.classList.remove('is-dragging')
    }
    const onWheel = (event) => {
      if (focusedNodeId || searchOpen || transition.current) return
      event.preventDefault()
      const forward = new THREE.Vector3(0, 0, -1).applyQuaternion(camera.quaternion)
      camera.position.addScaledVector(forward, THREE.MathUtils.clamp(event.deltaY * 0.006, -2.2, 2.2))
    }

    element.addEventListener('mousedown', onPointerDown)
    element.addEventListener('wheel', onWheel, { passive: false })
    window.addEventListener('mousemove', onPointerMove)
    window.addEventListener('mouseup', onPointerUp)
    return () => {
      element.removeEventListener('mousedown', onPointerDown)
      element.removeEventListener('wheel', onWheel)
      window.removeEventListener('mousemove', onPointerMove)
      window.removeEventListener('mouseup', onPointerUp)
    }
  }, [camera, focusedNodeId, gl, searchOpen])

  useEffect(() => {
    if (focusedNodeId) {
      const node = NODES.find((candidate) => candidate.id === focusedNodeId)
      if (!node) return

      if (!previousFocus.current) {
        savedPose.current = {
          position: camera.position.clone(),
          quaternion: camera.quaternion.clone(),
        }
      }

      const nodePosition = new THREE.Vector3(...node.position)
      let approach = camera.position.clone().sub(nodePosition)
      if (approach.lengthSq() < 0.3 && savedPose.current) {
        approach = savedPose.current.position.clone().sub(nodePosition)
      }
      approach.normalize()
      const endPosition = nodePosition.clone().addScaledVector(approach, 1.65)
      endPosition.y += 0.12
      const endQuaternion = lookQuaternion(endPosition, nodePosition)
      startTransition(endPosition, endQuaternion, 0.92)
    } else if (previousFocus.current && savedPose.current) {
      const destination = savedPose.current
      startTransition(destination.position, destination.quaternion, 1.12, () => {
        savedPose.current = null
      })
    }

    previousFocus.current = focusedNodeId
  }, [camera, focusedNodeId, startTransition])

  useEffect(() => {
    if (cameraHomeSignal === 0) return
    savedPose.current = null
    previousFocus.current = null
    startTransition(HOME_POSITION, lookQuaternion(HOME_POSITION, HOME_TARGET), 1.2)
  }, [cameraHomeSignal, startTransition])

  useFrame((state, delta) => {
    const frameDelta = Math.min(delta, 0.05)

    if (transition.current) {
      const current = transition.current
      const elapsed = (performance.now() - current.startedAt) / 1000
      const raw = Math.min(elapsed / current.duration, 1)
      const eased = raw * raw * (3 - 2 * raw)
      camera.position.lerpVectors(current.startPosition, current.endPosition, eased)
      camera.quaternion.slerpQuaternions(current.startQuaternion, current.endQuaternion, eased)

      if (raw >= 1) {
        const euler = new THREE.Euler().setFromQuaternion(camera.quaternion, 'YXZ')
        pitch.current = euler.x
        yaw.current = euler.y
        transition.current = null
        current.onComplete?.()
      }
    } else if (!focusedNodeId && !searchOpen) {
      const speed = keys.current.ShiftLeft || keys.current.ShiftRight ? 13 : 4.7
      const forward = new THREE.Vector3(0, 0, -1).applyQuaternion(camera.quaternion)
      const right = new THREE.Vector3(1, 0, 0).applyQuaternion(camera.quaternion)
      const move = new THREE.Vector3()

      if (keys.current.KeyW || keys.current.ArrowUp) move.add(forward)
      if (keys.current.KeyS || keys.current.ArrowDown) move.sub(forward)
      if (keys.current.KeyD || keys.current.ArrowRight) move.add(right)
      if (keys.current.KeyA || keys.current.ArrowLeft) move.sub(right)
      if (keys.current.Space || keys.current.KeyE) move.y += 1
      if (keys.current.KeyC || keys.current.KeyQ || keys.current.ControlLeft) move.y -= 1

      if (move.lengthSq() > 0) {
        move.normalize().multiplyScalar(speed * frameDelta)
        camera.position.add(move)
      }

      camera.quaternion.setFromEuler(new THREE.Euler(pitch.current, yaw.current, 0, 'YXZ'))
    }

    const elapsed = state.clock.elapsedTime
    if (elapsed - lastPoseUpdate.current > 0.2) {
      setCameraPosition(camera.position.toArray())
      lastPoseUpdate.current = elapsed
    }
  })

  return null
}
