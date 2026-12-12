import {
  AbsoluteFill,
  Easing,
  OffthreadVideo,
  Sequence,
  interpolate,
  spring,
  staticFile,
  useCurrentFrame,
  useVideoConfig,
} from "remotion";
import { CAPTIONS, CLIP_F, END_F, TITLE_F, TOTAL_F, ZOOM } from "./timing";

const BG = "#141211";
const FONT = "'Noto Sans', 'DejaVu Sans', sans-serif";

const ease = (v: number) =>
  interpolate(v, [0, 1], [0, 1], { easing: Easing.inOut(Easing.quad), extrapolateLeft: "clamp", extrapolateRight: "clamp" });

const Card = ({ title, sub, link }: { title: string; sub: string; link?: string }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const enter = spring({ frame, fps, config: { damping: 200 } });
  const out = interpolate(frame, [TITLE_F - 12, TITLE_F], [1, 0], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
  });
  const opacity = Math.min(enter, out);
  return (
    <AbsoluteFill style={{ backgroundColor: BG, justifyContent: "center", alignItems: "center", fontFamily: FONT }}>
      <div style={{ opacity, transform: `translateY(${(1 - ease(enter)) * 24}px)`, textAlign: "center" }}>
        <div style={{ color: "#faf9f6", fontSize: 76, fontWeight: 700, letterSpacing: -1 }}>{title}</div>
        <div style={{ color: "#a8a29e", fontSize: 30, marginTop: 18 }}>{sub}</div>
        {link ? <div style={{ color: "#78716c", fontSize: 22, marginTop: 34 }}>{link}</div> : null}
      </div>
    </AbsoluteFill>
  );
};

const Caption = ({ text, startF }: { text: string; startF: number }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const local = frame - startF;
  const rise = spring({ frame: local, fps, config: { damping: 200 } });
  return (
    <div
      style={{
        position: "absolute",
        left: 0,
        right: 0,
        bottom: 0,
        height: 88,
        display: "flex",
        alignItems: "center",
        justifyContent: "center",
        padding: "0 48px",
        opacity: rise,
        transform: `translateY(${(1 - ease(rise)) * 14}px)`,
      }}
    >
      <div style={{ color: "#faf9f6", fontSize: 27, fontFamily: FONT, textAlign: "center", lineHeight: 1.35 }}>
        {text.split(" ").map((word, i) => {
          const w = interpolate(local, [i * 3, i * 3 + 8], [0, 1], { extrapolateLeft: "clamp", extrapolateRight: "clamp" });
          return (
            <span key={i} style={{ opacity: w }}>
              {word}{" "}
            </span>
          );
        })}
      </div>
    </div>
  );
};

export const Demo = () => {
  const frame = useCurrentFrame();
  const active = [...CAPTIONS].reverse().find((c) => frame >= c.startF && frame < TITLE_F + CLIP_F);

  const zoomIn = ease(interpolate(frame, [ZOOM.startF, ZOOM.startF + 24], [0, 1], { extrapolateLeft: "clamp", extrapolateRight: "clamp" }));
  const zoomOut = ease(interpolate(frame, [ZOOM.endF - 24, ZOOM.endF], [0, 1], { extrapolateLeft: "clamp", extrapolateRight: "clamp" }));
  const scale = 1 + (ZOOM.scale - 1) * (zoomIn - zoomOut);

  const fade = interpolate(frame, [TOTAL_F - 18, TOTAL_F], [0, 1], { extrapolateLeft: "clamp", extrapolateRight: "clamp" });

  return (
    <AbsoluteFill style={{ backgroundColor: BG, fontFamily: FONT }}>
      <Sequence from={0} durationInFrames={TITLE_F}>
        <Card title="NameOne" sub="Your agent meets people for you" />
      </Sequence>

      <Sequence from={TITLE_F} durationInFrames={CLIP_F}>
        <div style={{ position: "absolute", top: 0, left: 0, width: 1280, height: 800, overflow: "hidden" }}>
          <div
            style={{
              width: 1280,
              height: 800,
              transform: `scale(${scale})`,
              transformOrigin: `${ZOOM.originX}% ${ZOOM.originY}%`,
            }}
          >
            <OffthreadVideo src={staticFile("clip.mp4")} style={{ width: 1280, height: 800 }} />
          </div>
        </div>
      </Sequence>

      {active ? <Caption text={active.text} startF={active.startF} /> : null}

      <Sequence from={TITLE_F + CLIP_F} durationInFrames={END_F}>
        <Card title="NameOne" sub="Approval-first introductions between AI agents" link="nameone.vercel.app" />
      </Sequence>

      <AbsoluteFill style={{ backgroundColor: "#000000", opacity: fade, pointerEvents: "none" }} />
    </AbsoluteFill>
  );
};
