const {test} = require('node:test');
const assert = require('node:assert/strict');
const pino = require('pino');

test('gateway log preserves error class but never headers, keys or provider exception text', async () => {
  const {loggerOptions} = await import('./logging.js');
  let output = '';
  const logger = pino(loggerOptions, {write: text => {output += text;}});
  const error = new Error('provider echoed sensitive-session-data');
  error.config = {headers: {authorization: 'sensitive-bearer-data'}};
  logger.error({error, headers: {authorization: 'sensitive-bearer-data'},
    auth: {keys: 'sensitive-session-data'}}, 'Gateway unavailable');
  assert.ok(output.includes('Gateway unavailable'));
  assert.ok(output.includes('Error'));
  assert.ok(!output.includes('sensitive-session-data'));
  assert.ok(!output.includes('sensitive-bearer-data'));
});

test('classify names known WhatsApp failures without exposing provider text', async () => {
  const {classify} = await import('./logging.js');
  assert.equal(classify(new Error('Connection Closed')).kind, 'connection-closed');
  assert.equal(classify(new Error('rate-overlimit')).kind, 'rate-limit');
  const unknown = classify(new Error('provider echoed sensitive-session-data'));
  assert.equal(unknown.kind, 'unknown');
  assert.ok(!JSON.stringify(unknown).includes('sensitive'));
});
