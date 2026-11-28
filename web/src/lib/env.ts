const env = ((import.meta as any).env ?? {}) as Record<string, string | undefined>
export const MOCK = env.VITE_MOCK === '1'
export const AUTH_MODE = (env.VITE_AUTH_MODE ?? 'local') as 'local' | 'cognito'
export const COGNITO = { authority: env.VITE_COGNITO_AUTHORITY ?? '', clientId: env.VITE_COGNITO_CLIENT_ID ?? '' }
