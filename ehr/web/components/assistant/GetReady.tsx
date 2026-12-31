// What stands below a patient's name in "Get me ready for today" (lib/assistant/ready.ts): up to four short groups, each entry with its own day. Spans, because the whole row is one button.
import type { Part } from "@/lib/assistant/ready";

export const GetReady = ({ parts }: { parts: Part[] }) => parts.length
  ? <span className="ready">{parts.map((p) => <span key={p.label} className="part" data-testid="ready-part" data-label={p.label}><b>{p.label}</b><span>{p.items.map((x) => <span key={x} className="got">{x}</span>)}{p.more > 0 && <span className="got muted">and {p.more} more</span>}</span></span>)}</span>
  : <span className="ready muted small" data-testid="ready-none">No entry of this kind was found.</span>;
