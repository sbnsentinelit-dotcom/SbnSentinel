/** Existing persistent logins and tab-only sessions are both supported. */
export function authStorage(): Storage {
  return sessionStorage.getItem('token') ? sessionStorage : localStorage;
}

export function clearLogin() {
  for (const storage of [sessionStorage, localStorage]) {
    for (const key of ['token', 'user', 'userRole']) storage.removeItem(key);
  }
}
