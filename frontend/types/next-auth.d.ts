import 'next-auth';
import 'next-auth/jwt';

declare module 'next-auth' {
  interface User {
    accessToken?: string;
    backendUserId?: string;
    isNewUser?: boolean;
    onboardingCompleted?: boolean;
  }

  interface Session {
    user: {
      id?: string;
      name?: string | null;
      email?: string | null;
      image?: string | null;
    };
    accessToken?: string;
    isNewUser?: boolean;
    onboardingCompleted?: boolean;
    syncError?: string;
  }
}

declare module 'next-auth/jwt' {
  interface JWT {
    accessToken?: string;
    // Issue and expiry time (ms) of accessToken, so it is renewed after a day and the session
    // never outlives it.
    accessTokenIssuedAt?: number;
    accessTokenExpires?: number;
    sub?: string;
    proxyUser?: string;
    backendUserId?: string;
    isNewUser?: boolean;
    onboardingCompleted?: boolean;
    syncError?: string;
  }
}
