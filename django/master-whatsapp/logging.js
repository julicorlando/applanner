// Provider error objects may contain request headers or session keys.
// Keep stable diagnostic identifiers; discard provider messages and stacks.
export const loggerOptions = {
  level: 'warn',
  serializers: {
    error: error => ({name: error?.name || 'Error', code: error?.code}),
    err: error => ({name: error?.name || 'Error', code: error?.code}),
  },
  redact: {
    paths: ['auth', 'creds', 'keys', 'token', 'password', 'headers.authorization',
      'req.headers.authorization', '*.password', '*.access_token', '*.token'],
    censor: '[REDACTED]',
  },
};

// Classifica o erro do WhatsApp por palavras conhecidas (sem gravar o texto do provedor).
const KNOWN = [
  ['Connection Closed', 'connection-closed'], ['Connection Terminated', 'connection-closed'],
  ['Timed Out', 'timeout'], ['rate-overlimit', 'rate-limit'], ['not-authorized', 'not-authorized'],
  ['forbidden', 'forbidden'], ['item-not-found', 'not-found'], ['bad-request', 'bad-request'],
  ['No sessions', 'crypto-session'], ['SessionError', 'crypto-session'], ['Bad MAC', 'crypto-session'],
  ['PreKey', 'crypto-session'], ['SenderKey', 'crypto-session'], ['internal-server-error', 'server-error'],
  ['service-unavailable', 'server-error'], ['ECONNRESET', 'network'], ['ETIMEDOUT', 'network'],
];
export function classify(error) {
  const text = String(error?.message || '');
  const found = KNOWN.find(([needle]) => text.includes(needle));
  const status = Number(error?.output?.statusCode || error?.data?.code || 0) || undefined;
  return {kind: found ? found[1] : 'unknown', status, name: error?.name || 'Error'};
}
