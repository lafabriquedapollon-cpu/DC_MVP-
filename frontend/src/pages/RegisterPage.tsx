import React, { useState, useEffect } from 'react';
import { SignupEmailVerification } from './SignupEmailVerification';
import { useNavigate, Link, useSearchParams } from 'react-router-dom';
import { authService } from '../services/auth';
import { Lock, Mail, User, AlertCircle, Loader2, ArrowRight } from 'lucide-react';
import { motion } from 'framer-motion';
import Logo from '../assets/logo.png';
import toast from 'react-hot-toast';

export const RegisterPage: React.FC = () => {
  const [searchParams] = useSearchParams();
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [fullName, setFullName] = useState('');
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');
  const [success, setSuccess] = useState(false);
  const [verificationEmail, setVerificationEmail] = useState<string | null>(null);
  const [acceptTerms, setAcceptTerms] = useState(false);
  const [acceptPrivacy, setAcceptPrivacy] = useState(false);
  useNavigate();

  // Capture des paramètres URL pour pré-remplir le formulaire
  useEffect(() => {
    const nameParam = searchParams.get('full_name');
    const emailParam = searchParams.get('email');
    if (nameParam) setFullName(nameParam);
    if (emailParam) setEmail(emailParam);
  }, [searchParams]);

  const handleRegister = async (e: React.FormEvent) => {
    e.preventDefault();
    setLoading(true);
    setError('');

    try {
      const result = await authService.register(email, password, fullName, acceptTerms, acceptPrivacy);
      setPassword('');
      if (result?.status === 'request_received') {
        setVerificationEmail(email.trim());
        return;
      }
      setSuccess(true);
      toast.success('Demande envoyée avec succès !');
    } catch (err: any) {
      setError(err.response?.data?.detail || err.message || 'Une erreur est survenue lors de l\'inscription.');
      toast.error('Échec de l\'inscription');
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="min-h-screen bg-[#F8FAFC] flex items-center justify-center p-6 relative overflow-hidden">
      {/* Background Decor */}
      <div className="absolute top-[-5%] right-[-5%] w-[30%] h-[30%] bg-primary/5 rounded-full blur-3xl animate-pulse" />
      <div className="absolute bottom-[-5%] left-[-5%] w-[30%] h-[30%] bg-primary/10 rounded-full blur-3xl animate-pulse" />

      <motion.div 
        initial={{ opacity: 0, scale: 0.95 }}
        animate={{ opacity: 1, scale: 1 }}
        className="w-full max-w-md"
      >
        <div className="bg-card/80 backdrop-blur-xl border border-white p-8 rounded-3xl shadow-2xl shadow-primary/10">
          <div className="flex flex-col items-center mb-8">
            <Link to="/login" className="mb-4">
              <img src={Logo} alt="Digital Crown" className="h-16 w-auto" />
            </Link>
            <h1 className="font-bold text-text-main text-lg uppercase tracking-wider">Rejoindre l'Elite</h1>
            <p className="text-text-muted text-xs mt-1 text-center">
              Demandez votre accès à Digital Crown Elite.
            </p>
          </div>

          {verificationEmail !== null ? (
            <SignupEmailVerification email={verificationEmail} onBack={() => setVerificationEmail(null)} />
          ) : success ? (
            <motion.div 
              initial={{ opacity: 0, y: 10 }}
              animate={{ opacity: 1, y: 0 }}
              className="flex flex-col items-center text-center p-6 bg-background rounded-2xl border border-border-main"
            >
              <div className="w-16 h-16 bg-green-100 text-green-600 rounded-full flex items-center justify-center mb-4 shadow-inner">
                <svg className="w-8 h-8" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={3}>
                  <path strokeLinecap="round" strokeLinejoin="round" d="M5 13l4 4L19 7" />
                </svg>
              </div>
              <h2 className="text-lg font-black text-text-main mb-2">Demande Envoyée</h2>
              <p className="text-sm font-bold text-text-muted mb-6">
                Votre compte a bien été enregistré.<br/><br/>
                Il est actuellement <strong>en attente de validation</strong> par notre équipe (SuperAdmin). Après activation, connectez-vous pour configurer votre cabinet dans l'onboarding.
              </p>
              <Link to="/login" className="px-6 py-3 bg-slate-900 text-white font-bold rounded-xl shadow-md hover:bg-slate-800 transition-colors">
                Retour à l'accueil
              </Link>
            </motion.div>
          ) : (
            <form onSubmit={handleRegister} className="space-y-5">
            <div>
              <label htmlFor="register-full-name" className="block text-sm font-bold text-text-main mb-1.5 ml-1">Nom Complet</label>
              <div className="relative">
                <User className="absolute left-4 top-1/2 -translate-y-1/2 text-text-muted w-5 h-5" />
                <input
                  id="register-full-name" type="text"
                  value={fullName}
                  onChange={(e) => setFullName(e.target.value)}
                  className="w-full pl-12 pr-4 py-3 bg-background/50 border border-border-main rounded-xl focus:ring-2 focus:ring-primary/20 focus:border-primary outline-none transition-all font-medium text-text-main"
                  placeholder="Dr. Jean Dupont"
                  required
                />
              </div>
            </div>

            <div>
              <label htmlFor="register-email" className="block text-sm font-bold text-text-main mb-1.5 ml-1">Email Professionnel</label>
              <div className="relative">
                <Mail className="absolute left-4 top-1/2 -translate-y-1/2 text-text-muted w-5 h-5" />
                <input
                  id="register-email" type="email"
                  value={email}
                  onChange={(e) => setEmail(e.target.value)}
                  className="w-full pl-12 pr-4 py-3 bg-background/50 border border-border-main rounded-xl focus:ring-2 focus:ring-primary/20 focus:border-primary outline-none transition-all font-medium text-text-main"
                  placeholder="REDACTED_EMAIL"
                  required
                />
              </div>
            </div>

            <div>
              <label htmlFor="register-password" className="block text-sm font-bold text-text-main mb-1.5 ml-1">Mot de passe</label>
              <div className="relative">
                <Lock className="absolute left-4 top-1/2 -translate-y-1/2 text-text-muted w-5 h-5" />
                <input
                  id="register-password" type="password" autoComplete="new-password"
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  className="w-full pl-12 pr-4 py-3 bg-background/50 border border-border-main rounded-xl focus:ring-2 focus:ring-primary/20 focus:border-primary outline-none transition-all font-medium text-text-main"
                  placeholder="8 caractères minimum"
                  minLength={8}
                  required
                />
              </div>
            </div>

            <div className="space-y-3 rounded-xl border border-border-main bg-background/70 p-4">
              <label className="flex items-start gap-3 text-xs font-semibold text-text-muted">
                <input
                  type="checkbox"
                  checked={acceptTerms}
                  onChange={(e) => setAcceptTerms(e.target.checked)}
                  className="mt-0.5 h-4 w-4 rounded border-border-hover text-primary focus:ring-primary/20"
                  required
                />
                <span>
                  J'accepte les{' '}
                  <Link to="/terms" className="text-primary hover:underline" target="_blank" rel="noreferrer">
                    Conditions Generales d'Utilisation
                  </Link>
                  .
                </span>
              </label>
              <label className="flex items-start gap-3 text-xs font-semibold text-text-muted">
                <input
                  type="checkbox"
                  checked={acceptPrivacy}
                  onChange={(e) => setAcceptPrivacy(e.target.checked)}
                  className="mt-0.5 h-4 w-4 rounded border-border-hover text-primary focus:ring-primary/20"
                  required
                />
                <span>
                  J'accepte la{' '}
                  <Link to="/privacy" className="text-primary hover:underline" target="_blank" rel="noreferrer">
                    Politique de Confidentialite
                  </Link>
                  .
                </span>
              </label>
            </div>

            {error && (
              <motion.div 
                initial={{ opacity: 0, x: -10 }}
                animate={{ opacity: 1, x: 0 }}
                className="flex items-center gap-3 p-3 bg-red-50 border border-red-100 text-red-600 rounded-xl text-xs font-medium"
              >
                <AlertCircle className="w-4 h-4 shrink-0" />
                <p>{error}</p>
              </motion.div>
            )}

            <button
              type="submit"
              disabled={loading || !acceptTerms || !acceptPrivacy}
              className="w-full bg-primary hover:bg-primary/90 text-white font-bold py-4 rounded-xl shadow-lg shadow-primary/20 transition-all flex items-center justify-center gap-2 disabled:opacity-50 mt-4 group"
            >
              {loading ? (
                <Loader2 className="w-5 h-5 animate-spin" />
              ) : (
                <>
                  Créer mon compte
                  <ArrowRight className="w-5 h-5 group-hover:translate-x-1 transition-transform" />
                </>
              )}
            </button>
          </form>
          )}

          {!success && verificationEmail === null && (
            <div className="mt-8 pt-6 border-t border-border-main flex flex-col items-center gap-4">
              <p className="text-sm text-text-muted">
                Déjà inscrit ?{' '}
                <Link to="/login" className="text-primary font-bold hover:underline">
                  Se connecter
                </Link>
              </p>
              
              <p className="text-[10px] text-text-muted text-center leading-relaxed">
                Les CGU et la politique de confidentialite doivent etre acceptees avant creation du compte.
                <br />© 2026 SANINOVA - Digital Crown Elite
              </p>
            </div>
          )}
        </div>
      </motion.div>
    </div>
  );
};
