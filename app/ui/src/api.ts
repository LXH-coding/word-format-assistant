function rawCall<T>(method: string, args: unknown[]): Promise<T> {
  return new Promise<T>((resolve, reject) => {
    const api = window.pywebview?.api as Record<string, (...a: unknown[]) => Promise<T>> | undefined;
    if (!api || typeof api[method] !== 'function') {
      reject(new Error('界面桥接尚未就绪，请稍候重试'));
      return;
    }
    Promise.resolve(api[method](...args)).then(resolve).catch((err: unknown) => {
      reject(err instanceof Error ? err : new Error(String(err)));
    });
  });
}

export async function callApi<T = Record<string, unknown>>(method: string, ...args: unknown[]): Promise<T> {
  const res = (await rawCall(method, args)) as { ok?: boolean; error?: string } & T;
  if (res && typeof res === 'object' && res.ok === false) {
    throw new Error(res.error || '操作失败');
  }
  return res;
}
