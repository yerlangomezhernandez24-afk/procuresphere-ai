import { Activity, AlertCircle, Workflow as WorkflowIcon } from 'lucide-react'
import type { ReactNode } from 'react'

export const MODE = 'Design Mode — Execution Not Enabled'

export function ModeNotice({ active = false }: { active?: boolean }) {
  return <div className="mode-notice"><Activity size={15} /> {active ? 'Ejecución local controlada' : MODE}</div>
}

export function ErrorNotice({ message, children }: { message: string; children?: ReactNode }) {
  return <div className="error-notice" role="alert"><AlertCircle size={19} /><div>{message}{children}</div></div>
}

export function Loading({ children }: { children: ReactNode }) {
  return <div className="loading-state" role="status"><span className="spinner" />{children}</div>
}

export function EmptyState({ title, description, children }: {
  title: string; description: string; children?: ReactNode
}) {
  return <div className="empty-state"><span className="feature-icon"><WorkflowIcon size={22} /></span>
    <h2>{title}</h2><p>{description}</p>{children}</div>
}

