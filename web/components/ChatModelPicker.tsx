type Props = {
  coding: boolean;
  codeMode: boolean;
  profile: string;
  options: { id: string; label: string; vision?: boolean }[];
  onMode: (code: boolean) => void;
  onProfile: (profile: string) => void;
};

export default function ChatModelPicker({ coding, codeMode, profile, options, onMode, onProfile }: Props) {
  return <>
    {coding && <select aria-label="Chat mode" value={codeMode ? "code" : "chat"}
      onChange={(e) => onMode(e.target.value === "code")}>
      <option value="chat">Chat</option>
      <option value="code">Code</option>
    </select>}
    <select className="model-select" value={profile} disabled={!options.length}
      onChange={(e) => onProfile(e.target.value)} aria-label="Model">
      {!options.length && <option value="default">No models available</option>}
      {options.map((p) => <option key={p.id} value={p.id}>{p.label}{p.vision ? " · Can read images" : ""}</option>)}
    </select>
  </>;
}
