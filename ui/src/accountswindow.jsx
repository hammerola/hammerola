// The Accounts window of the front page: the hub's accounts, for the hub's
// admin alone (the account menu's `Accounts`, HammerolaEntry.jsx; the routes
// are `admin` routes). It lists them, makes a new one, resets a password and
// deletes an account.
//
// It also gives roles on EVERY project, projects made later included: to one
// account in its row, and, on a hub with Google sign-in, to everybody who signs
// in with Google from the company domain (the row under the title). The
// strongest of an account's roles counts.
//
// A new account and a reset both answer with a ONE-TIME password, which the hub
// shows once and to the admin only. It is drawn as the link the person opens
// (`oneTimeLink`) with Copy, and the bare password under it. The admin's own
// account has no Delete: the hub refuses it, and the next start would make it
// again.

import React from 'react';

import { copyLines, COPY_LABELS } from './copytext.js';
import { closeOnEscape, NO_ANSWER } from './dialog.js';
import {
  AccountRefused, createAccount, deleteAccount, loadAccounts, loadCompany, oneTimeLink, resetAccountPassword,
  saveCompany, setHubRole,
} from './hub.js';
import {
  ACCENT_MONO, BODY_SANS, DIALOG_BOX, DIALOG_BTN, DIALOG_BUTTON, DIALOG_FIELD, DIALOG_OVERLAY, DANGER, NOTE_BOX, SUNKEN,
} from './panelstyle.js';
import { ROW, ROW_FIRST, roleSelect } from './roleselect.jsx';
import { css, MONO, SANS } from './style.jsx';

/** What the field for a new login says it is for. */
export const LOGIN_HINT = 'For Google sign-in, the person\'s Google address';

/** Under the link of a one-time password. */
export const sendLine = (login) => `Send this link to ${login}; it works until the first sign-in`;

/**
 * The roles of one account on single projects, `pid: role` each. `no projects`
 * only for an account with no role anywhere.
 */
export const projectsLine = ({ projects, role, company }) => {
  const held = Object.keys(projects || {}).sort();
  if (held.length) return held.map((pid) => `${pid}: ${projects[pid]}`).join(', ');
  return role || company ? '' : 'no projects';
};

/** The two roles on every project, as the dropdowns say them. */
const HUB_LABELS = Object.freeze({ read: 'Read all projects', write: 'Write all projects' });

const RANK = Object.freeze({ read: 1, write: 2 });
const rank = (role) => RANK[role] || 0;

/**
 * The dropdown of one account's row: `{value, options}`, '' standing for no role
 * of its own. With a role through the company domain '' says so, and only the
 * stronger roles are offered besides it: a weaker one changes nothing.
 */
export function hubRoleChoice({ role, company }, domain) {
  const options = { '': company ? `As ${domain}: ${company} all` : 'Chosen projects only' };
  Object.keys(HUB_LABELS).filter((key) => rank(key) > rank(company))
    .forEach((key) => { options[key] = HUB_LABELS[key]; });
  return { value: rank(role) > rank(company) ? role : '', options };
}

/** What to say of a failed call: the hub's own sentence, or one line for no answer. */
export const accountsTrouble = (error) => (error instanceof AccountRefused ? error.message : NO_ANSWER);

const SMALL = `${DIALOG_BUTTON};height:28px;padding:0 10px;font:600 11.5px ${SANS}`;
// A button that does nothing yet.
const UNARMED = `${DIALOG_BTN}font:600 12px ${SANS};user-select:none;${SUNKEN};color:var(--text-faint);cursor:default`;
// The accounts alone scroll when there are many, so what a click in a row opens
// under them (the confirmation, the one-time password, a refusal) is in sight.
// One or two rows are shorter than that floor and would leave a gap under them.
const LIST = 'flex:0 1 auto;min-height:140px;overflow:auto';
const SHORT_LIST = 'flex:none';
// The login of a row, wide enough that on a phone the controls go under it.
const LOGIN_CELL = `${ROW_FIRST};flex-basis:220px;display:flex;flex-direction:column;gap:2px`;

/**
 * The window. Props: `token` (the admin's), `admin` (the admin's login, whose
 * row has no Delete) and `onClose()`. Escape and a click outside the card close
 * it. `confirm` is `{kind: 'reset' | 'delete', login}` while one is asked, and
 * `issued` the one-time password on screen, `{login, password}`. `company` is
 * what the hub holds, `{domain, role}`, or null on a hub with neither Google nor
 * a company; `draft` is the same as typed and not yet saved, '' for no role, or
 * null.
 */
export class AccountsWindow extends React.Component {
  state = {
    list: null, failed: '', busy: false, login: '', confirm: null, typed: '', issued: null, copied: '',
    company: null, draft: null,
  };

  componentDidMount() {
    this.gone = false;
    this.stopEscape = closeOnEscape(() => this.props.onClose());
    this.load();
  }

  componentWillUnmount() {
    this.stopEscape();
    this.gone = true;
  }

  /** The accounts and the company domain, together: a row's dropdown names the domain. */
  load = () => Promise.all([
    loadAccounts(this.props.token),
    loadCompany(this.props.token).catch((error) => {
      // A hub with neither Google sign-in nor a company domain: not a failure.
      if (error instanceof AccountRefused && error.status === 404) return null;
      throw error;
    }),
  ]).then(
    ([list, company]) => { if (!this.gone) this.setState({ list, company }); },
    (error) => { if (!this.gone) this.setState({ failed: accountsTrouble(error) }); },
  );

  /**
   * One call, then the hub is read again. An answer with a `password` puts it on
   * screen; any other leaves the one there, which the hub shows only once.
   * One at a time; resolves with whether the call was made and succeeded.
   */
  async run(call, patch) {
    if (this.state.busy) return false;
    this.setState({ busy: true, failed: '' });
    let answer;
    try {
      answer = await call();
    } catch (error) {
      if (!this.gone) this.setState({ busy: false, failed: accountsTrouble(error), confirm: null });
      return false;
    }
    if (this.gone) return false;
    const issued = answer && answer.password
      ? { issued: { login: answer.login, password: answer.password }, copied: '' } : {};
    this.setState({ busy: false, confirm: null, typed: '', ...issued, ...patch });
    await this.load();
    return true;
  }

  create = () => {
    const login = this.state.login.trim();
    if (!login) return Promise.resolve();
    return this.run(() => createAccount(this.props.token, login), { login: '' });
  };

  /** The confirmed one of the two. */
  proceed = () => {
    const { confirm, typed, issued } = this.state;
    if (!confirm) return Promise.resolve();
    if (confirm.kind === 'reset') return this.run(() => resetAccountPassword(this.props.token, confirm.login));
    if (typed.trim() !== confirm.login) return Promise.resolve();
    return this.run(() => deleteAccount(this.props.token, confirm.login),
      issued && issued.login === confirm.login ? { issued: null } : {});
  };

  /** A role on every project, at once as the dropdown changes. */
  setRole = (login, role) => this.run(() => setHubRole(this.props.token, login, role || null));

  /** The company row's fields: what was typed, or else what the hub holds. */
  companyFields() {
    const { company, draft } = this.state;
    return draft || { domain: company.domain || '', role: company.role || '' };
  }

  editCompany = (patch) => this.setState({ draft: { ...this.companyFields(), ...patch } });

  /** Without a role there is nothing to keep a domain for: saving that removes the company. */
  companyChanged() {
    const { company } = this.state;
    const { domain, role } = this.companyFields();
    if (!role) return Boolean(company.role);
    return domain.trim() !== company.domain || role !== company.role;
  }

  save = async () => {
    if (!this.companyChanged()) return;
    const { domain, role } = this.companyFields();
    const saved = await this.run(() => saveCompany(this.props.token, domain.trim(), role || null));
    if (saved && !this.gone) this.setState({ draft: null });
  };

  copy = () => copyLines([oneTimeLink(this.state.issued.login, this.state.issued.password)])
    .then((copied) => { if (!this.gone) this.setState({ copied }); });

  ask = (kind, login) => this.setState({ confirm: { kind, login }, typed: '', failed: '' });

  row(account) {
    const { login } = account;
    const admin = login === this.props.admin;
    const choice = admin ? null : hubRoleChoice(account, this.state.company && this.state.company.domain);
    return (
      <div key={login} style={css(`${ROW};padding:8px 0;border-bottom:1px solid var(--line-soft)`)}>
        <div style={css(LOGIN_CELL)}>
          <span style={css(`font:600 12.5px ${MONO};overflow:hidden;text-overflow:ellipsis`)}>{login}</span>
          <span style={css(BODY_SANS + ';margin-top:0')}>
            {[account.one_time ? 'one-time password pending' : '', account.has_token ? 'has token' : '',
              admin ? 'every project' : projectsLine(account)].filter(Boolean).join(' · ')}
          </span>
        </div>
        {choice && roleSelect(choice.value, choice.options, this.state.busy, (role) => this.setRole(login, role))}
        <div style={css('display:flex;gap:8px')}>
          <div onClick={() => this.ask('reset', login)} style={css(DIALOG_BUTTON)}>Reset password</div>
          {!admin && (
            <div onClick={() => this.ask('delete', login)} style={css(`${DIALOG_BUTTON};color:var(--danger)`)}>Delete</div>
          )}
        </div>
      </div>
    );
  }

  /** The role of everybody who signs in with Google from the company domain. */
  drawCompany() {
    const { busy } = this.state;
    const { domain, role } = this.companyFields();
    const armed = this.companyChanged() && !busy;
    return (
      <div style={css(ROW)}>
        <span style={css(`font:500 12.5px ${SANS}`)}>Google accounts of</span>
        <input type="text" value={domain} placeholder="company.com" autoComplete="off" spellCheck="false"
               onChange={(event) => this.editCompany({ domain: event.target.value })}
               onKeyDown={(event) => { if (event.key === 'Enter') this.save(); }}
               style={css(`${DIALOG_FIELD};${ROW_FIRST}`)} />
        {roleSelect(role, { '': 'No access', ...HUB_LABELS }, busy, (value) => this.editCompany({ role: value }))}
        <div onClick={armed ? this.save : undefined} style={css(armed ? DIALOG_BUTTON : UNARMED)}>Save</div>
      </div>
    );
  }

  /** The one-time password on screen: the link, Copy, the password, who gets it. */
  drawIssued() {
    const { login, password } = this.state.issued;
    return (
      <div style={css(`${NOTE_BOX}${SUNKEN};margin-top:0;display:flex;flex-direction:column;gap:8px`)}>
        <span style={css(`font:500 11.5px ${MONO};word-break:break-all`)}>{oneTimeLink(login, password)}</span>
        <div style={css('display:flex;align-items:center;gap:8px')}>
          <div onClick={this.copy} style={css(SMALL)}>{COPY_LABELS[this.state.copied] || 'Copy'}</div>
          <span style={css(ACCENT_MONO)}>{password}</span>
        </div>
        <span style={css(BODY_SANS + ';margin-top:0')}>{sendLine(login)}</span>
      </div>
    );
  }

  drawConfirm() {
    const { confirm, typed, busy, list, company } = this.state;
    const reset = confirm.kind === 'reset';
    const back = company && list.some((account) => account.login === confirm.login && account.company)
      ? ` A Google sign-in from ${company.domain} makes the account again.` : '';
    const armed = reset || typed.trim() === confirm.login;
    return (
      <div style={css(`${NOTE_BOX}${DANGER};margin-top:0;display:flex;flex-direction:column;gap:8px`)}>
        <span style={css(`font:400 12px/1.6 ${SANS}`)}>
          {reset
            ? `${confirm.login} signs in again with a new one-time password; the old one stops working.`
            : `${confirm.login} loses every role.${back} Type the login to confirm.`}
        </span>
        {!reset && (
          <input type="text" value={typed} placeholder="login" autoComplete="off" spellCheck="false"
                 onChange={(event) => this.setState({ typed: event.target.value })}
                 onKeyDown={(event) => { if (event.key === 'Enter') this.proceed(); }}
                 style={css(`${DIALOG_FIELD};width:100%`)} />
        )}
        <div style={css('display:flex;justify-content:flex-end;gap:8px')}>
          <div onClick={() => this.setState({ confirm: null })} style={css(DIALOG_BUTTON)}>Cancel</div>
          <div onClick={armed && !busy ? this.proceed : undefined}
               style={css(armed
                 ? `${DIALOG_BTN}font:600 12px ${SANS};user-select:none;${DANGER};color:var(--danger);cursor:pointer`
                 : UNARMED)}>
            {reset ? 'Reset password' : 'Delete'}
          </div>
        </div>
      </div>
    );
  }

  render() {
    const { list, failed, login, confirm, issued, company } = this.state;
    return (
      <div onClick={this.props.onClose} style={css(DIALOG_OVERLAY)}>
        <div onClick={(event) => event.stopPropagation()} style={css(`${DIALOG_BOX};width:680px`)}>
          <div style={css(`font:700 15px ${SANS}`)}>Accounts</div>
          {company && this.drawCompany()}
          {list && <div style={css(list.length > 2 ? LIST : SHORT_LIST)}>{list.map((account) => this.row(account))}</div>}
          {confirm && this.drawConfirm()}
          {issued && this.drawIssued()}
          <div style={css('display:flex;align-items:center;gap:8px;margin-top:6px')}>
            <input type="text" placeholder="Login" title={LOGIN_HINT} value={login} autoComplete="off" spellCheck="false"
                   onChange={(event) => this.setState({ login: event.target.value })}
                   onKeyDown={(event) => { if (event.key === 'Enter') this.create(); }}
                   style={css(`${DIALOG_FIELD};flex:1;min-width:0`)} />
            <div onClick={this.create} style={css(DIALOG_BUTTON)}>New account</div>
          </div>
          <span style={css(BODY_SANS + ';margin-top:0')}>{LOGIN_HINT}</span>
          <div style={css(failed ? `font:400 11px/1.5 ${SANS};color:var(--danger)` : 'display:none')}>{failed}</div>
          <div style={css('display:flex;justify-content:flex-end')}>
            <div onClick={this.props.onClose} style={css(DIALOG_BUTTON)}>Close</div>
          </div>
        </div>
      </div>
    );
  }
}
