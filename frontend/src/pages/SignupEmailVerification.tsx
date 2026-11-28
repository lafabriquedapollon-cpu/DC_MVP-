import { useEffect, useRef, useState } from 'react';
import type { FormEvent } from 'react';
import { Link } from 'react-router-dom';
import { ShieldCheck, Mail } from 'lucide-react';
import { authService } from '../services/auth';

export function SignupEmailVerification({ email, onBack }: { email: string; onBack: () => void }) {
  const [password, setPassword] = useState('');
  const [code, setCode] = useState('');
  const [busy, setBusy] = useState(false);
  const [verified, setVerified] = useState(false);
  const [message, setMessage] = useState('');
  const [error, setError] = useState(false);
  const [cooldown, setCooldown] = useState(0);
  const pending = useRef(false);
  const generation = useRef(0);
  useEffect(() => {
    const clear = () => { generation.current++; pending.current = false; setPassword(''); setCode(''); setBusy(false); };
    const hide = () => { if (document.hidden) clear(); };
    window.addEventListener('pagehide', clear);
    document.addEventListener('visibilitychange', hide);
    return () => { generation.current++; window.removeEventListener('pagehide', clear); document.removeEventListener('visibilitychange', hide); };
  }, []);
  useEffect(() => {
    if (cooldown <= 0) return;
    const id = window.setTimeout(() => setCooldown(n => Math.max(0, n - 1)), 1000);
    return () => window.clearTimeout(id);
  }, [cooldown]);
  async function act(kind: 'verify' | 'resend') {
    if (pending.current || !password || (kind === 'verify' && !/^[0-9]{6}$/.test(code)) || (kind === 'resend' && cooldown > 0)) return;
    pending.current = true;
    const epoch = ++generation.current;
    setBusy(true); setMessage(''); setError(false);
    try {
      if (kind === 'verify') {
        const result = await authService.verifySignupEmail(email, password, code);
        if (epoch !== generation.current) return;
        if (result === true) { setVerified(true); setPassword(''); setCode(''); }
        else { setError(true); setMessage('Code non validé. Vérifiez vos informations ou demandez un nouveau code.'); }
      } else {
        await authService.resendSignupEmail(email, password);
        if (epoch !== generation.current) return;
        setCooldown(60); setCode('');
        setMessage('Si la demande est admissible, un nouveau code sera envoyé.');
      }
    } catch {
      if (epoch === generation.current) { setError(true); setMessage('Vérification indisponible. Réessayez ultérieurement.'); }
    } finally {
      if (epoch === generation.current) { setPassword(''); setCode(''); pending.current = false; setBusy(false); }
    }
  }
  function submit(e: FormEvent) { e.preventDefault(); void act('verify'); }
  if (verified) return <section aria-labelledby="otp-success" className="space-y-4 rounded-2xl border border-border-main bg-background p-5">
    <ShieldCheck className="text-green-700" aria-hidden size={32} />
    <h2 id="otp-success" className="text-lg font-bold text-text-main">Adresse e-mail vérifiée</h2>
    <p role="status" className="text-sm text-text-main">Votre demande reste en attente d’approbation. Aucun accès n’est encore activé.</p>
    <Link to="/login" className="block rounded-xl bg-primary px-4 py-3 text-center font-bold text-white">Retour à la connexion</Link>
  </section>;
  return <section aria-labelledby="otp-heading" className="space-y-4">
    <div className="flex items-start gap-3"><Mail className="text-primary shrink-0" aria-hidden size={24}/><div>
      <h2 id="otp-heading" className="text-lg font-bold text-text-main">Vérifiez votre adresse e-mail</h2>
      <p className="text-sm text-text-muted break-all">{email}</p>
    </div></div>
    <p className="text-sm text-text-muted">Si votre demande est admissible, un code à six chiffres vous est envoyé. Il expire après 10 minutes.</p>
    <form onSubmit={submit} className="space-y-4">
      <label htmlFor="signup-otp-password" className="block text-sm font-semibold text-text-main">Confirmez votre mot de passe</label>
      <input id="signup-otp-password" type="password" autoComplete="current-password" required maxLength={128} value={password} disabled={busy} onChange={e => setPassword(e.target.value)} className="w-full rounded-xl border border-border-main bg-background px-4 py-3 text-text-main focus-visible:outline-2 focus-visible:outline-primary"/>
      <label htmlFor="signup-otp-code" className="block text-sm font-semibold text-text-main">Code à six chiffres</label>
      <input id="signup-otp-code" type="text" inputMode="numeric" autoComplete="one-time-code" pattern="[0-9]{6}" required maxLength={6} value={code} disabled={busy} onChange={e => setCode(e.target.value.replace(/[^0-9]/g,''))} className="w-full rounded-xl border border-border-main bg-background px-4 py-3 text-lg tracking-widest text-text-main focus-visible:outline-2 focus-visible:outline-primary"/>
      <p role={error?'alert':'status'} className={error?'text-sm text-red-700':'text-sm text-text-muted'}>{message}</p>
      <button type="submit" disabled={busy || !password || code.length!==6} className="w-full min-h-12 rounded-xl bg-primary py-3 font-bold text-white disabled:opacity-50">Vérifier le code</button>
      <button type="button" disabled={busy || !password || cooldown>0} onClick={()=>void act('resend')} className="w-full min-h-12 rounded-xl border border-border-main px-3 py-3 font-semibold text-text-main disabled:opacity-50">{cooldown>0?'Renvoyer dans '+cooldown+' s':'Renvoyer le code'}</button>
    </form>
    <button type="button" disabled={busy} onClick={onBack} className="min-h-11 text-sm font-semibold text-primary underline">Modifier l’adresse ou reprendre l’inscription</button>
  </section>;
}
