"use client";

import { encryptPassword } from "@/lib/encrypt";
import React, { createContext, useContext, useEffect, useState } from "react";
import { useLogin } from "@/hooks/use-auth-mutations";

interface User {
  jwtToken: string;
  mpinSet: boolean;
  refreshToken: string;
  status: string;
  userId?: string;
}

interface AuthResponse {
  success: boolean;
  message: string;
  data?: User;
}

interface AuthContextType {
  login: (mobileNumber: string, password: string) => Promise  <AuthResponse>;
  
}

const AuthContext = createContext<AuthContextType | undefined>(undefined);

export function AuthProvider({ children }: { children: React.ReactNode }) {
  const [user, setUser] = useState<User | null>(null);
//   const [isLoading, setIsLoading] = useState(true);

  const { login: loginMutation } = useLogin(setUser);
  
  const login = async (mobileNumber: string, password: string): Promise<any> => {
    const encryptedPass = await encryptPassword(password);
    const response = await loginMutation({ mobileNumber, psswrd:encryptedPass });

    return response;
  };

  return (
    <AuthContext.Provider value={{login}}>
      {children}
    </AuthContext.Provider>
  );
}

export function useAuth(): AuthContextType {
  const context = useContext(AuthContext);
  if (context === undefined) {
    throw new Error("useAuth must be used within an AuthProvider");
  }
  return context;
}
