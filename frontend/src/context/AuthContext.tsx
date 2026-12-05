import React, { createContext, useContext, useEffect, useState } from "react";
import { api, getAuthToken, setAuthToken } from "@/api/client";
import type { RoleName, User } from "@/types";

interface AuthContextValue {
  user: User | null;
  loading: boolean;
  login: (
    username: string,
    password: string,
    expectedRole?: string,
    rememberMe?: boolean,
    otpCode?: string
  ) => Promise<User>;
  applyAuthSession: (token: string, nextUser: User, remember?: boolean) => void;
  refreshUser: () => Promise<void>;
  logout: () => void;
  hasRole: (...roles: RoleName[]) => boolean;
}

const AuthContext = createContext<AuthContextValue | undefined>(undefined);

const USER_KEY = "cmrl_itam_user";

function readStoredUser(): User | null {
  const raw = localStorage.getItem(USER_KEY) || sessionStorage.getItem(USER_KEY);
  try {
    return raw ? (JSON.parse(raw) as User) : null;
  } catch {
    return null;
  }
}

function writeStoredUser(user: User | null, remember = true): void {
  localStorage.removeItem(USER_KEY);
  sessionStorage.removeItem(USER_KEY);
  if (user) {
    const serialized = JSON.stringify(user);
    if (remember) {
      localStorage.setItem(USER_KEY, serialized);
    } else {
      sessionStorage.setItem(USER_KEY, serialized);
    }
  }
}

export function AuthProvider({ children }: { children: React.ReactNode }) {
  const [user, setUser] = useState<User | null>(() => readStoredUser());
  const [loading, setLoading] = useState<boolean>(!!getAuthToken());

  useEffect(() => {
    const token = getAuthToken();
    if (!token) {
      setLoading(false);
      return;
    }
    const isPersistent = !!localStorage.getItem("cmrl_itam_token");
    api
      .get<User>("/auth/me")
      .then((res) => {
        setUser(res.data);
        writeStoredUser(res.data, isPersistent);
      })
      .catch(() => {
        setAuthToken(null);
        writeStoredUser(null);
        setUser(null);
      })
      .finally(() => setLoading(false));
  }, []);

  const applyAuthSession = (token: string, nextUser: User, remember?: boolean) => {
    const persist = remember !== undefined ? remember : !!localStorage.getItem("cmrl_itam_token");
    setAuthToken(token, persist);
    writeStoredUser(nextUser, persist);
    setUser(nextUser);
  };

  const refreshUser = async () => {
    const res = await api.get<User>("/auth/me");
    const isPersistent = !!localStorage.getItem("cmrl_itam_token");
    setUser(res.data);
    writeStoredUser(res.data, isPersistent);
  };

  const login = async (
    username: string,
    password: string,
    expectedRole?: string,
    rememberMe = true,
    otpCode?: string
  ): Promise<User> => {
    const res = await api.post<{ access_token: string; user: User }>("/auth/login", {
      username,
      password,
      expected_role: expectedRole || undefined,
      otp_code: otpCode || undefined,
    });
    applyAuthSession(res.data.access_token, res.data.user, rememberMe);
    return res.data.user;
  };

  const logout = () => {
    if (getAuthToken()) {
      api.post("/auth/logout").catch(() => undefined);
    }
    setAuthToken(null);
    writeStoredUser(null);
    setUser(null);
  };

  const hasRole = (...roles: RoleName[]) => {
    if (!user) return false;
    return roles.includes(user.role.name);
  };

  return (
    <AuthContext.Provider value={{ user, loading, login, applyAuthSession, refreshUser, logout, hasRole }}>
      {children}
    </AuthContext.Provider>
  );
}

export function useAuth(): AuthContextValue {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth must be used inside AuthProvider");
  return ctx;
}
