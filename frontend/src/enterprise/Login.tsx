import { Boxes, Download, LockKeyhole } from 'lucide-react'
import { useState } from 'react'
import type { FormEvent } from 'react'
import { errorMessage, forgetOrganization } from '../api'
import { ErrorNotice } from '../ui'
import { enterpriseApi } from './client'
import type { Identity } from './types'

export function Login({ onLogin }: { onLogin: (identity: Identity) => void }) {
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  async function submit(event: FormEvent) {
    event.preventDefault()
    setError('')
    setBusy(true)
    forgetOrganization()
    try {
      onLogin(await enterpriseApi.login(email, password))
      setPassword('')
    } catch (cause) {
      setError(errorMessage(cause))
    } finally {
      setBusy(false)
    }
  }
  return <main className="login-shell">
    <section className="login-context">
      <div className="login-brand"><span className="brand-icon"><Boxes size={24} /></span>ProcureSphere <b>AI</b></div>
      <div className="login-intro"><span className="login-kicker">SOURCE-TO-PAY</span>
        <h2>Compras con control desde la solicitud.</h2>
        <p>Gestioná solicitudes, aprobaciones y reservas presupuestarias en el espacio de tu organización.</p>
      </div>
      <span className="login-foot">Entorno local · Datos sintéticos</span>
    </section>
    <section className="login-panel"><form className="login-form" onSubmit={submit}>
      <span className="feature-icon"><LockKeyhole size={22} /></span>
      <h1>Iniciar sesión</h1>
      <p>Usá la cuenta asignada a tu organización.</p>
      {error && <ErrorNotice message={error} />}
      <label>Correo electrónico<input type="email" autoComplete="username" maxLength={254}
        value={email} onChange={event => setEmail(event.target.value)} required /></label>
      <label>Contraseña<input type="password" autoComplete="current-password" maxLength={128}
        value={password} onChange={event => setPassword(event.target.value)} required /></label>
      <button className="button primary" disabled={busy}>{busy ? 'Ingresando…' : 'Ingresar'}</button>
      <p className="field-hint"><Download size={14} /> La guía de demostración indica cómo consultar las cuentas locales.</p>
    </form></section>
  </main>
}

