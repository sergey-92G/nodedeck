export class ExtensionError extends Error {}

export function errorMessage(error, fallback) {
  return error instanceof ExtensionError ? error.message : fallback;
}
