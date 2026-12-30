"use client";

import { useEffect, useSyncExternalStore } from "react";
import { useRouter, usePathname } from "next/navigation";
import { Box, CircularProgress } from "@mui/material";
import { authApi } from "@/lib/api";

interface AuthCheckProps {
  children: React.ReactNode;
}

const subscribeToNothing = (): (() => void) => () => {};
const isLoggedInOnServer = (): boolean => false;

export default function AuthCheck({ children }: AuthCheckProps) {
  const router = useRouter();
  const pathname = usePathname();
  const isLoginPage = pathname === "/login";
  // The server has no localStorage. The server snapshot keeps the first
  // client render equal to the server HTML, so hydration does not fail.
  const isLoggedIn = useSyncExternalStore(
    subscribeToNothing,
    authApi.isLoggedIn,
    isLoggedInOnServer,
  );

  useEffect(() => {
    if (!isLoginPage && !authApi.isLoggedIn()) {
      router.replace("/login");
    }
  }, [isLoggedIn, isLoginPage, router]);

  // Show loading while checking auth (except on login page)
  if (!isLoginPage && !isLoggedIn) {
    return (
      <Box display="flex" justifyContent="center" alignItems="center" minHeight="100vh">
        <CircularProgress />
      </Box>
    );
  }

  return <>{children}</>;
}
