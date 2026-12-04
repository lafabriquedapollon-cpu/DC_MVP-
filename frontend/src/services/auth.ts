import axios from 'axios';
import { API_BASE, completeDesktopSessionExit } from './api';
import { workstationModeService } from './workstationMode';

const API_URL = `${API_BASE}/api`;

async function fetchCurrentUserFromSession() {
  const response = await axios.get(`${API_URL}/auth/me`, {
    withCredentials: true,
  });
  return response.data;
}

export const authService = {
  /**
   * Login (Local API, qui vérifiera la licence Firebase via le middleware)
   */
  async login(email: string, password: string) {
    const formData = new URLSearchParams();
    formData.append('username', email);
    formData.append('password', password);

    const response = await axios.post(`${API_URL}/auth/login`, formData, {
      withCredentials: true,
    });

    const data = response.data;
    if (data.access_token) {
      localStorage.setItem('token', data.access_token);
    }
    if (data.refresh_token) {
      localStorage.setItem('refresh_token', data.refresh_token);
    }
    
    return data;
  },

  /**
   * Logout (Local)
   */
  async logout() {
    const token = localStorage.getItem('token');
    const refreshToken = localStorage.getItem('refresh_token');
    try {
      await axios.post(
        `${API_URL}/auth/logout`,
        { refresh_token: refreshToken || '' },
        {
          withCredentials: true,
          headers: token ? { Authorization: `Bearer ${token}` } : undefined,
        }
      );
    } catch { /* logout best-effort */ }
    if (window.location.pathname.startsWith('/mobile')) {
      // Keep the existing mobile session path unchanged.
      localStorage.removeItem('token');
      localStorage.removeItem('refresh_token');
      window.location.href = '/login';
    } else {
      completeDesktopSessionExit();
    }
  },

  /**
   * Récupérer le token actuel (Access Token Local)
   */
  getToken() {
    return localStorage.getItem('token') || null;
  },

  /**
   * Vérifie si un JWT local est expiré
   */
  isTokenExpired(token: string): boolean {
    try {
      const payload = JSON.parse(atob(token.split('.')[1]));
      return payload.exp * 1000 < Date.now();
    } catch {
      return true;
    }
  },

  /**
   * Vérifier si l'utilisateur est authentifié
   */
  async isAuthenticated() {
    const token = this.getToken();
    if (!token) {
      try {
        const bootstrap = await workstationModeService.getBootstrapState();
        return bootstrap.authenticated === true;
      } catch {
        return false;
      }
    }

    if (this.isTokenExpired(token)) {
      try {
        const refreshToken = localStorage.getItem('refresh_token') || '';
        const response = await axios.post(
          `${API_URL}/auth/refresh`,
          { refresh_token: refreshToken },
          { withCredentials: true }
        );
        if (response.data.access_token) {
          localStorage.setItem('token', response.data.access_token);
          if (response.data.refresh_token) {
            localStorage.setItem('refresh_token', response.data.refresh_token);
          }
          return true;
        }
      } catch {
        localStorage.removeItem('token');
        localStorage.removeItem('refresh_token');
        try {
          await fetchCurrentUserFromSession();
          return true;
        } catch {
          return false;
        }
      }
    }

    return true;
  },

  /**
   * Récupérer l'utilisateur actuel
   */
  async getCurrentUser() {
    const token = this.getToken();
    try {
      if (!token) {
        return await fetchCurrentUserFromSession();
      }

      const response = await axios.get(`${API_URL}/auth/me`, {
        withCredentials: true,
        headers: { Authorization: `Bearer ${token}` },
      });
      return response.data;
    } catch {
      try {
        return await fetchCurrentUserFromSession();
      } catch {
        return null;
      }
    }
  },

  /**
   * Récupérer le profil complet
   */
  async getFullProfile() {
    return await this.getCurrentUser();
  },

  /**
   * Envoyer un email de réinitialisation de mot de passe
   */
  async resetPassword(email: string) {
    // A remplacer par un appel API local ou Firebase si nécessaire
    console.log("Password reset disabled during Firebase migration for", email);
  },

  /**
   * Connexion via Google OAuth (redirect vers le backend)
   */
  loginWithGoogle() {
    window.location.href = `${API_URL}/auth/google/authorize`;
  },

  /**
   * Créer un nouveau compte (Cloud/SaaS)
   */
  async register(email: string, password: string, fullName: string, acceptTerms = false, acceptPrivacy = false) {
    const response = await axios.post(`${API_URL}/auth/signup`, {
      email,
      password,
      nom_complet: fullName,
      accept_terms: acceptTerms,
      accept_privacy: acceptPrivacy,
    });
    return response.data;
  },

  async verifySignupEmail(email: string, password: string, code: string): Promise<boolean> {
    const r=await fetch(API_URL+'/auth/signup-email/verify',{method:'POST',credentials:'omit',cache:'no-store',redirect:'error',headers:{'Content-Type':'application/json'},body:JSON.stringify({email,password,code})});
    if(!r.ok)throw Error('Verification unavailable');
    const body=await r.json();
    return body?.verified===true;
  },

  async resendSignupEmail(email: string, password: string): Promise<void> {
    const r=await fetch(API_URL+'/auth/signup-email/resend',{method:'POST',credentials:'omit',cache:'no-store',redirect:'error',headers:{'Content-Type':'application/json'},body:JSON.stringify({email,password})});
    if(r.status!==202)throw Error('Verification unavailable');
  },

  async previewTrialCode(code: string) {
    const response = await axios.get(`${API_URL}/public/trial-code/${encodeURIComponent(code)}`);
    return response.data;
  },

  async activateTrial(input: {
    code: string;
    email: string;
    password: string;
    nom_complet: string;
    cabinet_name?: string;
    accept_terms: boolean;
    accept_privacy: boolean;
  }) {
    const response = await axios.post(`${API_URL}/public/activate-trial`, input);
    return response.data;
  },
};
