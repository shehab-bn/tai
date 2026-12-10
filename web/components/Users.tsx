"use client";

import { useEffect, useState, type FormEvent } from "react";
import { api, type Account } from "@/lib/api";

const roles = ["viewer", "operator", "admin"] as const;

function RoleSelect({ value = "viewer", disabled }: { value?: Account["role"]; disabled?: boolean }) {
  return (
    <select name="role" defaultValue={value} disabled={disabled} aria-label="Role">
      {roles.map((role) => <option key={role}>{role}</option>)}
    </select>
  );
}

function PasswordInput() {
  return (
    <label>
      New password
      <input name="password" type="password" minLength={10} required autoComplete="new-password" />
    </label>
  );
}

export default function Users({ currentUser }: { currentUser: string }) {
  const [accounts, setAccounts] = useState<Account[] | null>(null);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState("");
  const [status, setStatus] = useState("");

  useEffect(() => {
    api.users().then(setAccounts).catch((err) => setError(err.message));
  }, []);

  async function change(action: () => Promise<unknown>, message: string, form?: HTMLFormElement) {
    setPending(true);
    setError("");
    setStatus("");
    try {
      await action();
      form?.reset();
      setStatus(message);
      setAccounts(await api.users());
    } catch (err) {
      setError(err instanceof Error ? err.message : "Account request failed");
    } finally {
      setPending(false);
    }
  }

  function add(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget;
    const fields = new FormData(form);
    void change(() => api.addUser({
      email: String(fields.get("email")),
      name: String(fields.get("name")),
      role: String(fields.get("role")),
      password: String(fields.get("password")),
    }), "User added.", form);
  }

  return (
    <div className="page">
      <div className="page-inner">
        <h1>Users</h1>
        <h2>Add user</h2>
        <form className="row" onSubmit={add}>
          <label>Email <input name="email" type="email" required /></label>
          <label>Name <input name="name" /></label>
          <label>Role <RoleSelect /></label>
          <PasswordInput />
          <button className="btn" disabled={pending}>Add user</button>
        </form>
        {error && <p className="error" role="alert">{error}</p>}
        {status && <p role="status">{status}</p>}
        {accounts && (
          <table>
            <thead>
              <tr><th>Account</th><th>Status</th><th>Role</th><th>Actions</th></tr>
            </thead>
            <tbody>
              {accounts.map((account) => (
                <tr key={account.id}>
                  <td>{account.name}<br />{account.email}</td>
                  <td>{account.disabled ? "Disabled" : account.locked_until > Date.now() / 1000 ? "Locked" : "Active"}</td>
                  <td>
                    <form className="row" aria-label={`Role for ${account.email}`} onSubmit={(event) => {
                      event.preventDefault();
                      const role = String(new FormData(event.currentTarget).get("role"));
                      void change(() => api.changeUserRole(account.email, role), "Role updated.");
                    }}>
                      <RoleSelect key={account.role} value={account.role} disabled={account.email === currentUser.toLowerCase()} />
                      <button className="btn" disabled={pending || account.email === currentUser.toLowerCase()}>Save role</button>
                    </form>
                  </td>
                  <td>
                    <details>
                      <summary>Reset password</summary>
                      <form className="row" aria-label={`Reset password for ${account.email}`} onSubmit={(event) => {
                        event.preventDefault();
                        const form = event.currentTarget;
                        const password = String(new FormData(form).get("password"));
                        void change(() => api.resetUserPassword(account.email, password), "Password reset.", form);
                      }}>
                        <PasswordInput />
                        <button className="btn" disabled={pending}>Reset password</button>
                      </form>
                    </details>
                    <button className="btn" disabled={pending || account.email === currentUser.toLowerCase()}
                      onClick={() => {
                        if (account.disabled || window.confirm(`Disable ${account.email} and revoke their sessions?`)) {
                          void change(() => api.setUserDisabled(account.email, !account.disabled),
                            account.disabled ? "User enabled." : "User disabled.");
                        }
                      }}>
                      {account.disabled ? "Enable" : "Disable"}
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
    </div>
  );
}
