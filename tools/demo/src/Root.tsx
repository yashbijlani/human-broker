import { Composition } from "remotion";
import { Demo } from "./Demo";
import { FPS, TOTAL_F } from "./timing";

export const RemotionRoot = () => (
  <Composition
    id="Demo"
    component={Demo}
    durationInFrames={TOTAL_F}
    fps={FPS}
    width={1280}
    height={888}
  />
);
