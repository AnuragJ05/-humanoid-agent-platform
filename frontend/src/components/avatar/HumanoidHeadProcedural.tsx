import { useMemo, useRef } from "react";
import { useFrame } from "@react-three/fiber";
import { RoundedBox } from "@react-three/drei";
import * as THREE from "three";
import type { AvatarEmotion, AvatarState } from "../../store/useAgentStore";
import { lipSync } from "./lipsync";
import { mouthShapeFor } from "./visemes";
import { paletteFor } from "./palette";

/**
 * Procedural 3D robot bust — metallic chassis, visor optics, antenna, and a
 * small torso so it reads as hardware (not a flat emoji sphere). Keeps the same
 * animation hooks as the older head (blink, viseme jaw, emotion brows).
 */
export function HumanoidHeadProcedural({
  state,
  emotion,
}: {
  state: AvatarState;
  emotion: AvatarEmotion;
}) {
  const palette = useMemo(() => paletteFor(state, emotion), [state, emotion]);

  const rig = useRef<THREE.Group>(null!);
  const head = useRef<THREE.Group>(null!);
  const ring = useRef<THREE.Mesh>(null!);
  const antenna = useRef<THREE.Group>(null!);
  const eyeL = useRef<THREE.Mesh>(null!);
  const eyeR = useRef<THREE.Mesh>(null!);
  const lidL = useRef<THREE.Mesh>(null!);
  const lidR = useRef<THREE.Mesh>(null!);
  const browL = useRef<THREE.Mesh>(null!);
  const browR = useRef<THREE.Mesh>(null!);
  const upperLip = useRef<THREE.Mesh>(null!);
  const lowerLip = useRef<THREE.Mesh>(null!);
  const jaw = useRef<THREE.Group>(null!);
  const mouthCorners = useRef<THREE.Mesh>(null!);

  const accentColor = useMemo(() => new THREE.Color(palette.accent), [palette.accent]);
  const baseColor = useMemo(() => new THREE.Color(palette.base), [palette.base]);

  useFrame(({ clock }) => {
    const t = clock.getElapsedTime();

    if (rig.current) {
      const sway = state === "thinking" ? 0.18 : 0.08;
      rig.current.rotation.y = Math.sin(t * 0.55) * sway;
      rig.current.position.y = Math.sin(t * 1.25) * 0.025;
      const targetTiltX = state === "listening" ? 0.08 : 0;
      rig.current.rotation.x += (targetTiltX - rig.current.rotation.x) * 0.07;
    }

    if (head.current) {
      head.current.rotation.y = Math.sin(t * 0.65) * 0.06;
    }

    if (antenna.current) {
      antenna.current.rotation.z = Math.sin(t * 1.8) * 0.12 + (state === "thinking" ? Math.sin(t * 3) * 0.08 : 0);
    }

    if (ring.current) {
      ring.current.rotation.z += state === "thinking" ? 0.04 : 0.01;
      ring.current.rotation.x = Math.sin(t * 0.75) * 0.35;
      const mat = ring.current.material as THREE.MeshStandardMaterial;
      mat.color = accentColor;
      mat.emissive = accentColor;
      mat.emissiveIntensity = 1.15 * (0.55 + palette.glow);
    }

    const blinkRate = state === "listening" ? 1.25 : state === "thinking" ? 0.65 : 0.9;
    const blink = Math.max(0, 1 - Math.pow(Math.sin(t * blinkRate), 24));
    if (lidL.current) lidL.current.scale.y = 1 - blink;
    if (lidR.current) lidR.current.scale.y = 1 - blink;

    if (eyeL.current && eyeR.current) {
      for (const eye of [eyeL.current, eyeR.current]) {
        const mat = eye.material as THREE.MeshStandardMaterial;
        mat.color = accentColor;
        mat.emissive = accentColor;
        mat.emissiveIntensity = 2.4 * (0.45 + palette.glow);
      }
    }

    if (browL.current && browR.current) {
      const targetTiltL = palette.brow * 0.35 + (state === "thinking" ? 0.08 : 0);
      const targetTiltR = -palette.brow * 0.35 - (state === "thinking" ? 0.08 : 0);
      browL.current.rotation.z += (targetTiltL - browL.current.rotation.z) * 0.12;
      browR.current.rotation.z += (targetTiltR - browR.current.rotation.z) * 0.12;
      const browLift = palette.brow > 0 ? palette.brow * 0.04 : 0;
      browL.current.position.y = 0.38 + browLift;
      browR.current.position.y = 0.38 + browLift;
      const browMatL = browL.current.material as THREE.MeshStandardMaterial;
      const browMatR = browR.current.material as THREE.MeshStandardMaterial;
      browMatL.color = accentColor;
      browMatR.color = accentColor;
    }

    let shape = mouthShapeFor("sil", 0);
    if (state === "speaking") {
      const sample = lipSync.sample();
      shape = mouthShapeFor(sample.viseme, sample.weight);
      if (sample.weight === 0) {
        const fake = 0.12 + Math.abs(Math.sin(t * 16)) * 0.22;
        shape = { width: 0.55, openness: fake, roundness: 0.1, jaw: fake * 0.55 };
      }
    }

    if (upperLip.current && lowerLip.current && jaw.current) {
      const opening = shape.openness;
      const widthScale = 0.55 + shape.width * 0.65;
      upperLip.current.scale.x = widthScale * (1 - shape.roundness * 0.55);
      lowerLip.current.scale.x = widthScale * (1 - shape.roundness * 0.55);
      upperLip.current.position.y = -0.28 + opening * 0.05;
      lowerLip.current.position.y = -0.36 - opening * 0.14;
      upperLip.current.position.z = 0.52 + shape.roundness * 0.04;
      lowerLip.current.position.z = 0.52 + shape.roundness * 0.04;
      jaw.current.rotation.x = -shape.jaw * 0.38;
    }

    if (mouthCorners.current) {
      const smile = palette.brow * 0.12;
      mouthCorners.current.position.y = -0.44 + smile;
    }
  });

  const metal = {
    roughness: 0.42,
    metalness: 0.78,
  };

  return (
    <group ref={rig}>
      {/* Upper torso / shoulders */}
      <RoundedBox
        position={[0, -1.02, 0]}
        args={[1.45, 0.52, 0.82]}
        radius={0.14}
        smoothness={4}
      >
        <meshStandardMaterial color={baseColor} {...metal} />
      </RoundedBox>
      <mesh position={[0, -0.68, 0]} rotation={[0, 0, Math.PI / 2]}>
        <cylinderGeometry args={[0.26, 0.32, 0.28, 24]} />
        <meshStandardMaterial color={baseColor} {...metal} />
      </mesh>

      {/* Head chassis */}
      <group ref={head} position={[0, -0.02, 0]}>
        <RoundedBox args={[1.12, 0.98, 0.92]} radius={0.14} smoothness={4} castShadow receiveShadow>
          <meshStandardMaterial
            color={baseColor}
            emissive={accentColor}
            emissiveIntensity={palette.glow * 0.25}
            {...metal}
          />
        </RoundedBox>

        {/* Front plate inset */}
        <RoundedBox position={[0, 0, 0.46]} args={[0.95, 0.72, 0.08]} radius={0.06} smoothness={3}>
          <meshStandardMaterial color={baseColor} roughness={0.55} metalness={0.65} />
        </RoundedBox>

        {/* Side vents */}
        <mesh position={[-0.58, -0.05, 0.15]} rotation={[0, 0, Math.PI / 2]}>
          <cylinderGeometry args={[0.14, 0.14, 0.06, 16]} />
          <meshStandardMaterial color={baseColor} {...metal} />
        </mesh>
        <mesh position={[0.58, -0.05, 0.15]} rotation={[0, 0, Math.PI / 2]}>
          <cylinderGeometry args={[0.14, 0.14, 0.06, 16]} />
          <meshStandardMaterial color={baseColor} {...metal} />
        </mesh>

        {/* Optics */}
        <mesh ref={eyeL} position={[-0.26, 0.14, 0.52]}>
          <sphereGeometry args={[0.075, 24, 24]} />
          <meshStandardMaterial color={accentColor} emissive={accentColor} emissiveIntensity={2.4} />
        </mesh>
        <mesh ref={eyeR} position={[0.26, 0.14, 0.52]}>
          <sphereGeometry args={[0.075, 24, 24]} />
          <meshStandardMaterial color={accentColor} emissive={accentColor} emissiveIntensity={2.4} />
        </mesh>

        <mesh ref={lidL} position={[-0.26, 0.14, 0.58]}>
          <boxGeometry args={[0.2, 0.028, 0.015]} />
          <meshStandardMaterial color={baseColor} roughness={0.5} metalness={0.7} />
        </mesh>
        <mesh ref={lidR} position={[0.26, 0.14, 0.58]}>
          <boxGeometry args={[0.2, 0.028, 0.015]} />
          <meshStandardMaterial color={baseColor} roughness={0.5} metalness={0.7} />
        </mesh>

        <mesh ref={browL} position={[-0.28, 0.38, 0.56]}>
          <boxGeometry args={[0.26, 0.022, 0.018]} />
          <meshStandardMaterial color={accentColor} emissive={accentColor} emissiveIntensity={1.1} />
        </mesh>
        <mesh ref={browR} position={[0.28, 0.38, 0.56]}>
          <boxGeometry args={[0.26, 0.022, 0.018]} />
          <meshStandardMaterial color={accentColor} emissive={accentColor} emissiveIntensity={1.1} />
        </mesh>

        {/* Speaker / voice grille */}
        <mesh ref={upperLip} position={[0, -0.28, 0.52]}>
          <boxGeometry args={[0.42, 0.035, 0.04]} />
          <meshStandardMaterial color={accentColor} emissive={accentColor} emissiveIntensity={1.2} />
        </mesh>
        <group ref={jaw} position={[0, -0.36, 0.52]}>
          <mesh ref={lowerLip}>
            <boxGeometry args={[0.42, 0.04, 0.04]} />
            <meshStandardMaterial color={accentColor} emissive={accentColor} emissiveIntensity={1.2} />
          </mesh>
        </group>

        <mesh ref={mouthCorners} position={[0, -0.44, 0.51]}>
          <boxGeometry args={[0.32, 0.016, 0.025]} />
          <meshStandardMaterial color={accentColor} emissive={accentColor} emissiveIntensity={0.85} />
        </mesh>

        {/* Helmet ring */}
        <mesh ref={ring} rotation={[Math.PI / 2, 0, 0]} position={[0, 0.08, 0]}>
          <torusGeometry args={[1.22, 0.018, 12, 64]} />
          <meshStandardMaterial color={accentColor} emissive={accentColor} emissiveIntensity={1.15} />
        </mesh>

        {/* Antenna */}
        <group ref={antenna} position={[0.38, 0.52, -0.15]}>
          <mesh position={[0, 0.22, 0]}>
            <cylinderGeometry args={[0.035, 0.045, 0.44, 12]} />
            <meshStandardMaterial
              color={accentColor}
              emissive={accentColor}
              emissiveIntensity={0.9}
              metalness={0.85}
              roughness={0.25}
            />
          </mesh>
          <mesh position={[0, 0.46, 0]}>
            <sphereGeometry args={[0.07, 16, 16]} />
            <meshStandardMaterial color={accentColor} emissive={accentColor} emissiveIntensity={2} />
          </mesh>
        </group>
      </group>

      <ambientLight intensity={0.45} />
      <directionalLight position={[4, 6, 5]} intensity={0.85} />
      <directionalLight position={[-4, 2, -2]} intensity={0.35} color="#a8b0bc" />
      <pointLight position={[-2.5, 1.5, 3]} intensity={1.1} color={accentColor} />
      <pointLight position={[2, -1, 2]} intensity={0.45} />
    </group>
  );
}
