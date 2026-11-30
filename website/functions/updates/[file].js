const RELEASE_DOWNLOAD_BASE =
  'https://github.com/vahaah/stanene/releases/latest/download/';

const ALLOWED_FILE = /^[A-Za-z0-9._ -]+$/;

export function onRequest({ request, params }) {
  if (request.method !== 'GET' && request.method !== 'HEAD') {
    return new Response('Method Not Allowed', {
      status: 405,
      headers: { Allow: 'GET, HEAD' },
    });
  }
  const raw = String(params?.file ?? '');
  let decoded;
  try {
    decoded = decodeURIComponent(raw);
  } catch {
    return new Response('Bad Request', { status: 400 });
  }
  if (
    !decoded ||
    decoded === '.' ||
    decoded === '..' ||
    decoded.includes('..') ||
    !ALLOWED_FILE.test(decoded)
  ) {
    return new Response('Not Found', { status: 404 });
  }
  const asset = decoded.replace(/ /g, '.');
  const location = `${RELEASE_DOWNLOAD_BASE}${encodeURIComponent(asset)}`;
  return new Response(null, {
    status: 302,
    headers: {
      Location: location,
      'Cache-Control': 'no-cache',
      'Strict-Transport-Security': 'max-age=63072000; includeSubDomains; preload',
      'X-Content-Type-Options': 'nosniff',
    },
  });
}
