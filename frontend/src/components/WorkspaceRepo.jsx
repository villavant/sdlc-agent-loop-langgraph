import { FolderGit2, ExternalLink } from "lucide-react";

// El repo de GitHub del workspace (uno por workspace, un PR por corrida
// publicada). Sin publicaciones todavía, explica cuándo aparece.
export default function WorkspaceRepo({ repo, className = "" }) {
  if (!repo) {
    return (
      <span className={`flex items-center gap-1.5 text-[11px] text-muted-foreground ${className}`}>
        <FolderGit2 className="size-3.5" /> Sin repo todavía: se crea al publicar la primera corrida en GitHub.
      </span>
    );
  }
  return (
    <span className={`flex flex-wrap items-center gap-x-2 gap-y-1 text-[11.5px] ${className}`}>
      <FolderGit2 className="size-3.5 text-accent" />
      <a href={repo.url} target="_blank" rel="noreferrer" className="font-medium text-accent hover:underline">
        {repo.full_name || repo.url}
      </a>
      <span className="text-muted-foreground">
        {repo.private ? "privado" : "público"} · {repo.prs} {repo.prs === 1 ? "PR" : "PRs"}
      </span>
      {repo.last_pr_url && (
        <a href={repo.last_pr_url} target="_blank" rel="noreferrer" className="flex items-center gap-0.5 text-accent hover:underline">
          último PR <ExternalLink className="size-3" />
        </a>
      )}
    </span>
  );
}
