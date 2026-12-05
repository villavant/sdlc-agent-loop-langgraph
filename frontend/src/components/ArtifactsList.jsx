import { CodeBlock } from "./ui/code-block";

const LANGUAGE_BY_EXT = {
  py: "python",
  js: "javascript",
  jsx: "jsx",
  ts: "typescript",
  tsx: "tsx",
  md: "markdown",
  json: "json",
  yml: "yaml",
  yaml: "yaml",
  sh: "bash",
  css: "css",
  html: "markup",
  sql: "sql",
};

export default function ArtifactsList({ artifacts }) {
  return (
    <div className="flex flex-col gap-1.5">
      {artifacts.map((a, i) => (
        <details key={`${a.path}-${i}`} className="overflow-hidden rounded-md border border-border">
          <summary className="flex list-none items-center justify-between gap-2 px-2.5 py-1.5 text-xs cursor-pointer">
            <span>{a.path}</span>
            <span className="text-[10px] uppercase text-muted-foreground">{a.kind}</span>
          </summary>
          <CodeBlock
            code={a.content}
            filename={a.path}
            language={LANGUAGE_BY_EXT[a.kind] || "text"}
            accent="#002a8d"
            mode="light"
            className="max-h-[220px] rounded-none border-0 border-t"
            style={{ "--cb-border": "var(--color-border)" }}
          />
        </details>
      ))}
    </div>
  );
}
