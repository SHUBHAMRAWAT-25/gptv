"use client"

import { useMutation } from "@tanstack/react-query"
import { loginServer } from "@/actions/validatePass";

type VerifyOTPResponse = {
  success: boolean;
  message: string;
  token?: string;
  data?: {
    passSet: boolean;
  };
};

export function useLogin(setUser: (user: any) => void) {
  const {
    mutateAsync,
    isPending,
    isError,
    isSuccess,
    error,
  } = useMutation({
    mutationFn: async (params: { mobileNumber: string; psswrd: string }) => {
      const response = await loginServer(params);
      return response;
    },
  });

  return {
    login: mutateAsync,
    isPending,
    isError,
    isSuccess,
    error,
  };
}
