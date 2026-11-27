import { Plus, ScrollText, UsersRound } from 'lucide-react'
import { useCallback, useState } from 'react'
import type { FormEvent } from 'react'
import { errorMessage } from '../api'
import { ErrorNotice } from '../ui'
import { enterpriseApi } from './client'
import { roles } from './types'
import type { Department, Member, Role } from './types'
import { AuditTable, Heading, Pagination, Resource, useResource } from './ui'

export function AuditLog() {
  const [offset, setOffset] = useState(0)
  const load = useCallback(() => enterpriseApi.audit(offset), [offset])
  return <div className="page-stack">
    <Heading title="Registro de auditoría" description="Consultá las operaciones confirmadas en la organización activa." />
    <Resource resource={useResource(load)}>{page => <section className="business-card">
      <div className="business-card-head"><ScrollText size={19} /><h2>Eventos de negocio</h2></div>
      <AuditTable items={page.items} />
      <Pagination offset={offset} next={page.next_offset} onPage={setOffset} />
    </section>}</Resource>
  </div>
}

export function Memberships() {
  const [offset, setOffset] = useState(0)
  const [editing, setEditing] = useState<Member | 'new'>()
  const [notice, setNotice] = useState('')
  const load = useCallback(() => enterpriseApi.members(offset), [offset])
  const result = useResource(load)
  return <div className="page-stack">
    <Heading title="Usuarios y membresías" description="Administrá el acceso a la organización activa.">
      <button className="button primary" onClick={() => { setEditing('new'); setNotice('') }}>
        <Plus size={17} /> Nueva cuenta
      </button>
    </Heading>
    {notice && <p className="save-notice" role="status">{notice}</p>}
    {editing && <MemberEditor member={editing === 'new' ? undefined : editing}
      key={editing === 'new' ? 'new' : editing.id} onCancel={() => setEditing(undefined)}
      onSaved={() => { setEditing(undefined); setNotice('Membresía guardada. Los permisos cambian en la siguiente solicitud.'); result.refresh() }} />}
    <Resource resource={result}>{items => <section className="business-card">
      <div className="business-card-head"><UsersRound size={19} /><h2>Membresías</h2></div>
      {!items.length ? <p className="business-empty">No hay membresías en esta página.</p>
        : <div className="business-scroll"><table className="business-table">
          <thead><tr><th scope="col">Cuenta</th><th scope="col">Roles</th><th scope="col">Estado</th><th scope="col">Acción</th></tr></thead>
          <tbody>{items.map(member => <tr key={member.id}>
            <td><strong>{member.name}</strong><small>{member.email}</small></td>
            <td>{member.roles.map(role => roles[role]).join(', ')}</td>
            <td><span className={'badge ' + (member.active ? 'ready' : '')}>{member.active ? 'Activa' : 'Deshabilitada'}</span></td>
            <td><button className="table-link" onClick={() => { setEditing(member); setNotice('') }}>Editar membresía</button></td>
          </tr>)}</tbody>
        </table></div>}
      <Pagination offset={offset} next={items.length === 40 ? offset + 40 : null} onPage={setOffset} />
    </section>}</Resource>
  </div>
}

function MemberEditor({ member, onSaved, onCancel }: { member?: Member; onSaved: () => void; onCancel: () => void }) {
  return <Resource resource={useResource(enterpriseApi.departments)}>{departments =>
    <MemberForm {...{ member, onSaved, onCancel, departments }} />}</Resource>
}

function MemberForm({ member, departments, onSaved, onCancel }: {
  member?: Member; departments: Department[]; onSaved: () => void; onCancel: () => void
}) {
  const [name, setName] = useState('')
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [selected, setSelected] = useState<Role[]>(member?.roles ?? ['requester'])
  const [department, setDepartment] = useState(member?.department_id ?? '')
  const [active, setActive] = useState(member?.active ?? true)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  async function save(event: FormEvent) {
    event.preventDefault()
    setBusy(true); setError('')
    const fields = { roles: selected, department_id: department || null }
    try {
      if (member) await enterpriseApi.updateMember({ ...fields, id: member.id, active })
      else await enterpriseApi.createMember({ ...fields, name, email, password })
      setPassword(''); onSaved()
    } catch (cause) { setError(errorMessage(cause)) } finally { setBusy(false) }
  }
  return <form className="business-card business-form" onSubmit={save}>
    <h2>{member ? 'Editar membresía · ' + member.name : 'Crear cuenta local'}</h2>
    {error && <ErrorNotice message={error} />}
    <fieldset disabled={busy}><div className="business-fields">
      {!member && <>
        <label>Nombre<input required maxLength={100} value={name} onChange={e => setName(e.target.value)} /></label>
        <label>Correo electrónico<input required type="email" maxLength={254} value={email} onChange={e => setEmail(e.target.value)} /></label>
        <label>Contraseña inicial<input required type="password" autoComplete="new-password" minLength={16} maxLength={128}
          value={password} onChange={e => setPassword(e.target.value)} /></label>
      </>}
      <label>Departamento<select value={department} onChange={e => setDepartment(e.target.value)}>
        <option value="">Sin restricción departamental</option>
        {departments.map(item => <option key={item.id} value={item.id}>{item.name}</option>)}
      </select></label>
      {member && <label>Acceso<select value={active ? 'yes' : 'no'} onChange={e => setActive(e.target.value === 'yes')}>
        <option value="yes">Activo</option><option value="no">Deshabilitado</option>
      </select></label>}
    </div>
    <fieldset className="role-form"><legend>Roles</legend>{(Object.keys(roles) as Role[]).map(role =>
      <label key={role}><input type="checkbox" checked={selected.includes(role)} onChange={e =>
        setSelected(e.target.checked ? [...selected, role] : selected.filter(value => value !== role))} />{roles[role]}</label>)}
    </fieldset>
    <div className="actions"><button className="button primary" disabled={!selected.length}>Guardar membresía</button>
      <button type="button" className="button secondary" onClick={onCancel}>Cancelar edición</button></div>
    </fieldset>
  </form>
}

