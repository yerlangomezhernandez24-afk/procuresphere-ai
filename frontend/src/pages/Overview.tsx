import { ArrowUpRight, BookOpen, CheckCircle2, GitBranch, Layers3, Play, Plus, ShieldCheck, Workflow } from 'lucide-react'
import { EXAMPLE_ID, href } from '../navigation'
import { ModeNotice } from '../ui'

const capabilities = [
  { title: 'Diseño de procesos', icon: Workflow, text: 'Armá flujos con tareas, condiciones y aprobaciones humanas en un editor visual.' },
  { title: 'Validación del grafo', icon: ShieldCheck, text: 'Encontrá conexiones incompletas, ramas inválidas y ciclos antes de marcar un diseño como listo.' },
  { title: 'Revisiones guardadas', icon: Layers3, text: 'Recuperá diseños desde la biblioteca y detectá ediciones simultáneas antes de sobrescribir cambios.' },
]

export function Overview({ canEdit = true, executionEnabled = false }: { canEdit?: boolean; executionEnabled?: boolean }) {
  return <div className="page-stack">
    <div className="section-heading overview-heading"><div><h1>Vista general</h1>
      <p>Tu espacio de diseño para procesos de compras.</p></div>
      <ModeNotice active={executionEnabled} />
    </div>
    <section className="hero" aria-labelledby="hero-title">
      <div className="hero-copy">
        <div className="hero-kicker"><span /> SOURCE-TO-PAY</div>
        <h2 id="hero-title">Diseñá cómo<br /> fluye la compra<span>.</span></h2>
        <p>Convertí las reglas de adquisición en flujos visuales que tu equipo pueda revisar, validar y guardar.</p>
        <div className="actions">
          {canEdit && <a className="button primary" href={href('studio')}><Plus size={18} /> Nuevo workflow</a>}
          <a className="button hero-secondary" href={href('library')}><BookOpen size={17} /> Ver biblioteca</a>
        </div>
      </div>
      <div className="hero-visual" aria-hidden="true">
        <div className="hero-flow">
          <div className="hero-node"><span className="mini-icon start"><Play size={17} /></span><div><small>INICIO</small>Solicitud de equipos</div></div>
          <div className="hero-wire" />
          <div className="hero-node"><span className="mini-icon condition"><GitBranch size={17} /></span><div><small>CONDICIÓN</small>Política de compras</div></div>
          <div className="hero-wire branch" />
          <div className="hero-node"><span className="mini-icon human_approval"><ShieldCheck size={17} /></span><div><small>APROBACIÓN</small>Revisión financiera</div></div>
        </div>
      </div>
    </section>
    <section aria-labelledby="capability-heading">
      <h2 className="area-title" id="capability-heading">Panel de diseño</h2>
      <div className="feature-grid">
        {capabilities.map(({ title, icon: Icon, text }) => <article className="feature-card" key={title}>
          <span className="feature-icon"><Icon size={21} strokeWidth={1.8} /></span>
          <h3>{title}</h3><p>{text}</p>
        </article>)}
      </div>
    </section>
    <section className="sample-card">
      <span className="feature-icon"><CheckCircle2 size={22} /></span>
      <div><h2>IT Equipment Procurement Approval</h2><p>Ejemplo sintético · Solicitud, presupuesto y aprobación de equipos informáticos.</p></div>
      <a href={href('studio', EXAMPLE_ID)} className="button secondary">Abrir ejemplo <ArrowUpRight size={16} /></a>
    </section>
  </div>
}

