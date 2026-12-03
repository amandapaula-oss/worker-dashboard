# -*- coding: utf-8 -*-
"""Audita a coluna `alias` da tabela pessoas (o dash usa alias -> CPF para casar custo com apontamento).
Achado em 03/12: varios aliases sao o nome de OUTRA pessoa (Felipe Natan com alias 'Douglas Henrique Braun',
Carlos Eduardo Barbosa com 'Grassiane|Priscilla|Wenderson|Wesley' etc.), o que leva o custo de uma pessoa a
ser rateado pelas horas de outra. Ok da Amanda: "corrige no dash sim".

Alias suspeito = nao se parece com o nome nem com a razao social da propria pessoa.
  - se o alias tem dono claro (nome exato, ou primeiro+ultimo nome unico, em pessoas ou na Central) com OUTRO CPF:
    sai daqui e vai para o alias do dono (se ainda nao estiver la);
  - se nao tem dono claro: sai (fica na lista).
Uso: python _audita_alias_pessoas.py <central_df.pkl> [--apply]"""
import difflib, json, re, sys, unicodedata
from collections import defaultdict
import httpx, pandas as pd
from _supabase_creds import load_creds

APPLY = '--apply' in sys.argv
url, key = load_creds()
H = {'apikey': key, 'Authorization': f'Bearer {key}', 'Content-Type': 'application/json'}
CON = {'DA', 'DE', 'DO', 'DAS', 'DOS', 'E'}


def nn(v):
    v = unicodedata.normalize('NFKD', str(v or '')).encode('ascii', 'ignore').decode().upper()
    return ' '.join(re.sub(r'[^A-Z0-9 ]', ' ', v).split())


def toks(v):
    return [w for w in nn(v).split() if w not in CON]


def parecido(a, b):
    """mesma pessoa? primeiro nome parecido e (ultimo nome parecido ou um contido no outro)"""
    ta, tb = toks(a), toks(b)
    if not ta or not tb:
        return False
    A, B = nn(a), nn(b)
    if A.startswith(B) or B.startswith(A):
        return True
    r0 = difflib.SequenceMatcher(None, ta[0], tb[0]).ratio()
    if r0 < 0.8:
        return False
    if len(ta) == 1 or len(tb) == 1:
        return True
    resto_a, resto_b = set(ta[1:]), set(tb[1:])
    ini_b = {w[0] for w in tb[1:]}
    # iniciais (Eduardo B Silva) tem que bater com algum sobrenome
    if any(len(w) == 1 and w not in ini_b for w in ta[1:]):
        return False
    return bool(resto_a & resto_b) or difflib.SequenceMatcher(None, ta[-1], tb[-1]).ratio() >= 0.8


rows, o = [], 0
while True:
    r = httpx.get(f'{url}/rest/v1/pessoas', headers=H, params={'select': 'id,cpf,nome,razao_social,alias', 'offset': o, 'limit': 1000}, timeout=60).json()
    rows += r; o += 1000
    if len(r) < 1000:
        break
P = pd.DataFrame(rows)
P['cpfd'] = P.cpf.astype(str).str.replace(r'\D', '', regex=True)
c = pd.read_pickle(sys.argv[1])
c['cpfd'] = c['Worker ID'].astype(str).str.replace(r'\D', '', regex=True)

# donos possiveis de um nome: nome em pessoas, nome/razao na Central
dono = defaultdict(set)
for n, cp in zip(P.nome, P.cpfd):
    dono[nn(n)].add(cp)
for n, rs, cp in zip(P.nome, P.razao_social, P.cpfd):
    if rs:
        dono[nn(rs)].add(cp)
for n, rs, cp in zip(c['Nome do Parceiro'], c['Razão Social'], c.cpfd):
    if len(cp) >= 11:
        dono[nn(n)].add(cp)
        if str(rs) not in ('nan', 'N/A', ''):
            dono[nn(rs)].add(cp)
fl = defaultdict(set)   # primeiro+ultimo -> cpfs
for k, cps in list(dono.items()):
    t = toks(k)
    if len(t) >= 2:
        fl[(t[0], t[-1])] |= cps
id_do_cpf = dict(zip(P.cpfd, P.id))
nome_do_cpf = dict(zip(P.cpfd, P.nome))


def quem_e(v, cp_atual):
    cps = dono.get(nn(v), set()) - {cp_atual}
    if len(cps) == 1 and not (dono.get(nn(v), set()) & {cp_atual}):
        return cps.pop()
    t = toks(v)
    if len(t) >= 2:
        cps = {x for x in fl.get((t[0], t[-1]), set()) if x != cp_atual}
        cps = {x for x in cps if x in nome_do_cpf and parecido(v, nome_do_cpf[x])}
        if len(cps) == 1:
            return cps.pop()
    # nome cortado de outra pessoa (Fabio Diniz dos Santos -> Fabio Diniz dos Santos Silva)
    if len(toks(v)) >= 3:
        cps = {x for k, s in dono.items() if k.startswith(nn(v) + ' ') for x in s} - {cp_atual}
        if len(cps) == 1:
            return cps.pop()
    return None


acoes = []
novo_alias = {r.id: [x for x in str(r.alias or '').split('|') if x.strip()] for r in P.itertuples()}
for r in P.itertuples():
    for v in [x for x in str(r.alias or '').split('|') if x.strip()]:
        if parecido(v, r.nome) or (r.razao_social and (parecido(v, r.razao_social) or nn(v) in nn(r.razao_social) or nn(r.razao_social) in nn(v))):
            continue
        # alias que e' razao social de PJ da propria pessoa na Central
        if r.cpfd in dono.get(nn(v), set()):
            continue
        cp = quem_e(v, r.cpfd)
        if not (cp and cp in id_do_cpf):
            # sem outro dono identificado: em geral razao social de MEI, empresa -> socio ou nome cortado. Fica.
            acoes.append((r.nome, v, 'mantido (sem outro dono)'))
            continue
        novo_alias[r.id] = [x for x in novo_alias[r.id] if x != v]
        if cp and cp in id_do_cpf:
            d = id_do_cpf[cp]
            ja = any(nn(x) == nn(v) for x in novo_alias[d]) or nn(nome_do_cpf[cp]) == nn(v)
            if not ja:
                novo_alias[d].append(v)
            acoes.append((r.nome, v, f'move para {nome_do_cpf[cp]}' + (' (ja estava)' if ja else '')))
        else:
            acoes.append((r.nome, v, 'remove (sem dono claro)'))
A = pd.DataFrame(acoes, columns=['pessoa', 'alias', 'acao'])
pd.set_option('display.width', 250); pd.set_option('display.max_rows', 500); pd.set_option('display.max_colwidth', 60)
print(f'{len(A)} aliases suspeitos em {A.pessoa.nunique()} pessoas')
print(A.to_string())
mud = {i: '|'.join(v) or None for i, v in novo_alias.items() if '|'.join(v) != '|'.join(x for x in str(P.set_index('id').alias.get(i) or '').split('|') if x.strip())}
print(f'\nregistros de pessoas alterados: {len(mud)}')
if not APPLY:
    raise SystemExit('--- DRY RUN ---')
json.dump(P[P.id.isin(mud)][['id', 'alias']].to_dict('records'), open('_backup_alias_pessoas_antes_0312.json', 'w', encoding='utf-8'), ensure_ascii=False)
for i, v in mud.items():
    httpx.patch(f'{url}/rest/v1/pessoas', headers=H, params={'id': f'eq.{i}'}, json={'alias': v}, timeout=60).raise_for_status()
print('OK')
