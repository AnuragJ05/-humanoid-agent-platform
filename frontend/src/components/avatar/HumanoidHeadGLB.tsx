import { useEffect, useMemo, useRef } from "react";
import { useFrame } from "@react-three/fiber";
import { useGLTF } from "@react-three/drei";
import * as THREE from "three";
import type { AvatarEmotion, AvatarState } from "../../store/useAgentStore";
import { lipSync } from "./lipsync";
import { paletteFor } from "./palette";
import { VISEMES } from "./visemes";

/**
 * Drives a glTF/GLB head with morph targets.
 *
 * Compatible naming conventions tried (in order) when looking up morph targets:
 *
 *   Visemes:
 *     - viseme_<id>            (Ready Player Me, Oculus)
 *     - mouth_<id>             (some custom rigs)
 *
 *   Eyes:
 *     - eyeBlinkLeft / eyeBlinkRight   (ARKit)
 *     - eyesClosed                     (ReadyPlayerMe single-shape)
 *
 *   Brows:
 *     - browInnerUp                    (ARKit, neutral focus)
 *     - browOuterUpLeft / browOuterUpRight
 *     - browDownLeft   / browDownRight (concerned)
 *
 *   Smile:
 *     - mouthSmileLeft / mouthSmileRight (ARKit)
 *
 * Anything missing in the model is silently skipped — the head still renders.
 */
export function HumanoidHeadGLB({
  url,
  state,
  emotion,
  onError,
}: {
  url: string;
  state: AvatarState;
  emotion: AvatarEmotion;
  onError?: () => void;
}) {
  // useGLTF caches by URL and suspends until ready.
  const gltf = useGLTF(url);
  const root = useRef<THREE.Group>(null!);
  const palette = useMemo(() => paletteFor(state, emotion), [state, emotion]);

  // Cache morph-target lookups so we don't walk the scene every frame.
  const morphsRef = useRef<MorphTargetIndex | null>(null);
  useEffect(() => {
    try {
      morphsRef.current = indexMorphs(gltf.scene);
    } catch (e) {
      console.warn("[HumanoidHeadGLB] failed to index morph targets", e);
      onError?.();
    }
  }, [gltf.scene, onError]);

  useFrame(({ clock }) => {
    const idx = morphsRef.current;
    if (!idx || !root.current) return;
    const t = clock.getElapsedTime();

    // Idle sway + listening lean.
    root.current.rotation.y = Math.sin(t * 0.6) * 0.12;
    const targetTiltX = state === "listening" ? 0.1 : 0;
    root.current.rotation.x += (targetTiltX - root.current.rotation.x) * 0.08;

    // Blink envelope.
    const blink = Math.max(0, 1 - Math.pow(Math.sin(t * 0.95), 24));
    setMorph(idx, "eyeBlinkLeft", blink);
    setMorph(idx, "eyeBlinkRight", blink);
    setMorph(idx, "eyesClosed", blink);

    // Brow / smile from emotion.
    setMorph(idx, "browInnerUp", state === "thinking" ? 0.4 : 0.15);
    setMorph(idx, "browOuterUpLeft", Math.max(0, palette.brow));
    setMorph(idx, "browOuterUpRight", Math.max(0, palette.brow));
    setMorph(idx, "browDownLeft", Math.max(0, -palette.brow));
    setMorph(idx, "browDownRight", Math.max(0, -palette.brow));
    setMorph(idx, "mouthSmileLeft", Math.max(0, palette.brow));
    setMorph(idx, "mouthSmileRight", Math.max(0, palette.brow));

    // Visemes — clear all, then push the active one.
    for (const v of VISEMES) {
      setMorph(idx, `viseme_${v}`, 0);
      setMorph(idx, `mouth_${v}`, 0);
    }
    if (state === "speaking") {
      const sample = lipSync.sample();
      const w = sample.weight;
      setMorph(idx, `viseme_${sample.viseme}`, w);
      setMorph(idx, `mouth_${sample.viseme}`, w);
      // Fallback wiggle when no schedule is active so the mouth still moves.
      if (w === 0) {
        const fake = 0.15 + Math.abs(Math.sin(t * 16)) * 0.25;
        setMorph(idx, "viseme_aa", fake);
        setMorph(idx, "mouth_aa", fake);
      }
    }
  });

  return (
    <group ref={root}>
      <primitive object={gltf.scene} />
      <ambientLight intensity={0.6} />
      <directionalLight position={[3, 3, 3]} intensity={0.7} />
      <pointLight position={[-2, 2, 2]} intensity={0.9} color={palette.accent} />
    </group>
  );
}

interface MorphTargetIndex {
  /** name → list of (mesh, morphIndex) — there can be more than one mesh
   *  carrying the same morph (e.g. body + teeth meshes share visemes). */
  [name: string]: Array<{ mesh: THREE.Mesh; index: number }>;
}

function indexMorphs(root: THREE.Object3D): MorphTargetIndex {
  const out: MorphTargetIndex = {};
  root.traverse((obj) => {
    const mesh = obj as THREE.Mesh;
    const dict = (mesh as any).morphTargetDictionary as Record<string, number> | undefined;
    const inf = (mesh as any).morphTargetInfluences as number[] | undefined;
    if (!dict || !inf) return;
    for (const [name, idx] of Object.entries(dict)) {
      const list = out[name] ?? (out[name] = []);
      list.push({ mesh, index: idx });
    }
  });
  return out;
}

function setMorph(idx: MorphTargetIndex, name: string, value: number): void {
  const targets = idx[name];
  if (!targets) return;
  const v = Math.max(0, Math.min(1, value));
  for (const { mesh, index } of targets) {
    const inf = (mesh as any).morphTargetInfluences as number[] | undefined;
    if (!inf) continue;
    inf[index] = v;
  }
}
