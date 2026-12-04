# -*- coding: utf-8 -*-
"""Q2/26 (abr-jun): refaz o rateio do custo de pessoas pelas HORAS APROVADAS NO SAP (Central de Fechamento),
no lugar da distribuicao por cliente que veio pronta na Base Unificada do Yuri (horas do Orange / cadastro).
Pedido da Amanda em 03/12: "pra q2 vamos refazer os rateios conforme os apontamentos";
"se ta com 0 horas apontadas no gerenciamento sap ja considera o custo pra nenhum cliente".

Escopo (custo de entrega):
 - fonte 'Base Unificada Q2', classificacao 'custo'
 - fonte CLTs/PJs (carga do P&L) billable, sem cliente
Fica fora: linhas classificadas como despesa (decisao de 26/11), REALOCFIN / 'Ajuste rateio', Hyper Q2
(ja rateado pelo SAP em 26/11), distratos, licencas, Razao, socios.

Regra (a mesma do Q3 de 26/11, com a hora do SAP):
 1. o total de cada pessoa-mes NAO muda; divide pelas horas aprovadas no SAP por Work Package
    (cliente ou projeto interno);
 2. >100h num cliente no mes -> 100% do custo nos WPs desse cliente;
 3. 0h aprovadas no SAP no mes -> sem cliente (fica na BU da pessoa);
 4. pessoa que nao aparece na Central (nem por CPF, nome ou razao social) -> fica como esta (lista).
Cliente / BU / apuracao do WP: receita do Q2 no mesmo PEP > base do Yuri no mesmo PEP > Q3 > Central.
Uso: python _q2_rateio_sap.py <central_df.pkl> <pasta_saida> [--apply]

_set_rateio_sap_central0412.py (04/12): derivado do _q2_rateio_sap.py so para SETEMBRO/26, com a Central de
Fechamento oficial de set exportada em 04/12 (fechamento_aprovacoes_04_12_2026.xlsx, 0 pendentes).
Pool de set = CLT/PJ da carga do P&L (rateio Q3 SAP 26.11) + os TDMs refeitos em 03/12. Mesma regra.
Uso: python _set_rateio_sap_central0412.py <central_df.pkl> <pasta_saida> --q3 [--apply]"""
import datetime, json, os, re, sys, unicodedata, uuid
from collections import defaultdict
import httpx, pandas as pd

os.environ.setdefault('SECRET_KEY', 'dbg-readonly'); os.environ.setdefault('ALLOWED_ORIGINS', '*')
from _supabase_creds import load_creds
url, key = load_creds()
os.environ['SUPABASE_URL'], os.environ['SUPABASE_SERVICE_KEY'] = url, key
import main
BK_DIR = os.path.dirname(os.path.abspath(__file__))

CENTRAL, OUT = sys.argv[1], sys.argv[2]
APPLY = '--apply' in sys.argv
H = {'apikey': key, 'Authorization': f'Bearer {key}', 'Content-Type': 'application/json'}
TRI = 'Q3' if '--q3' in sys.argv else 'Q2'
Q2M = ['2026-04', '2026-05', '2026-06']
Q3 = ['2026-07', '2026-08', '2026-09']
PERS = ['2026-09']  # so setembro
OUTROS = Q2M if TRI == 'Q3' else Q3
TAG = 'rateio Q3 set pelas horas SAP (Central 04/12)'


def npn(v):
    v = unicodedata.normalize('NFKD', str(v or '')).encode('ascii', 'ignore').decode().upper()
    return ' '.join(re.sub(r'[^A-Z0-9 ]', ' ', v).split())


def raiz(p):
    return str(p or '').split('.')[0].strip().upper()


def interno(wp):
    return bool(re.match(r'^BR\d{1,2}(INP|BO|BU)', str(wp or '').upper()))


def get_all(params):
    out, o = [], 0
    while True:
        r = httpx.get(f'{url}/rest/v1/nova_base', headers=H, params={**params, 'offset': o, 'limit': 1000}, timeout=180).json()
        out += r; o += 1000
        if len(r) < 1000:
            return pd.DataFrame(out)


# ---------------- Central (SAP) ----------------
c = pd.read_pickle(CENTRAL)
c['per'] = c['Mês'].astype(str).str[:7]
c = c[c.per.isin(Q2M + Q3)].copy()
c['cpf'] = c['Worker ID'].astype(str).str.replace(r'\D', '', regex=True)
c['h'] = pd.to_numeric(c['Horas aprovadas SAP (decimal)'], errors='coerce').fillna(0)
c['wp'] = c['Work Package'].astype(str).str.strip().str.upper()
c = c[c.wp.str.match(r'^BR\d{1,2}[A-Z]{2,4}\d+')]
nome_cpf, rs_cpf = {}, {}
for n, rs, cp in zip(c['Nome do Parceiro'], c['Razão Social'], c.cpf):
    if len(cp) >= 11:
        nome_cpf.setdefault(npn(n), cp)
        if str(rs) not in ('nan', '', 'None'):
            rs_cpf.setdefault(npn(rs), cp)
ap = c[c.h > 0].groupby(['cpf', 'per', 'wp']).agg(h=('h', 'sum'), cli_sap=('Cliente', 'first')).reset_index()
cpfs_central = {(cp, p) for cp, p in zip(c.cpf, c.per)}   # pessoa aparece na Central no mes (mesmo com 0h)
cpfs_any = set(c.cpf)
map_nome, _ = main._carregar_pessoal_depara()


import difflib
nomes_do_cpf = defaultdict(set)
for k, v in nome_cpf.items():
    nomes_do_cpf[v].add(k)
rs_do_cpf = defaultdict(set)
for k, v in rs_cpf.items():
    rs_do_cpf[v].add(k)


def confere(n, cp):
    """o CPF achado e' coerente com o nome da base? (o de-para 'pessoas' tem atalhos errados:
    Douglas Henrique Braun -> Felipe Natan; Eduardo B Silva -> Eduardo Guedes)"""
    if not cp or cp not in cpfs_any:
        return False
    if any(r.startswith(n) or n.startswith(r) for r in rs_do_cpf[cp]):
        return True
    t = n.split()
    for k in nomes_do_cpf[cp]:
        u = k.split()
        if not t or not u or difflib.SequenceMatcher(None, t[0], u[0]).ratio() < 0.85:
            continue
        iniciais = {w[0] for w in u[1:]}
        if all(w[0] in iniciais for w in t[1:] if len(w) == 1):
            return True
    return False


def cpf_de(nome):
    n = npn(nome)
    # 1) nome / razao social exatos na propria Central
    for cand in (nome_cpf.get(n), rs_cpf.get(n)):
        if cand:
            return cand
    # 2) de-para do dash (tabela pessoas), conferido
    cand = map_nome.get(main._norm_pessoa_nome(nome))
    if confere(n, cand):
        return cand
    # 3) nome truncado (a base corta em ~33 caracteres)
    if len(n) >= 20:
        hit = {v for k, v in list(nome_cpf.items()) + list(rs_cpf.items()) if k.startswith(n)}
        if len(hit) == 1:
            return hit.pop()
    # 4) primeiro + ultimo nome, unico e com as iniciais do meio batendo
    t = n.split()
    if len(t) >= 2:
        hit = {v for k, v in nome_cpf.items() if k.split()[:1] == t[:1] and k.split()[-1:] == t[-1:]}
        if len(hit) == 1 and confere(n, next(iter(hit))):
            return hit.pop()
    # 5) grafia diferente (Momteiro/Monteiro): parecido >= 0,9 e unico
    hit = difflib.get_close_matches(n, list(nome_cpf), n=2, cutoff=0.9)
    if len(hit) == 1 or (len(hit) == 2 and nome_cpf[hit[0]] == nome_cpf[hit[1]]):
        return nome_cpf[hit[0]]
    return None


# ---------------- nova_base ----------------
# q2 = trimestre que esta sendo refeito; q3 = o outro (so para achar cliente/BU de PEP)
q2 = get_all({'select': '*', 'periodo': f'in.({",".join(PERS)})'})
q3 = get_all({'select': 'periodo,fonte,fonte_dados,pep,pep_base,nome_pessoa,nome_cliente,vertical,apuracao_manual,receita,custo_rateado,classificacao',
              'periodo': f'in.({",".join(OUTROS)})'})
for d in (q2, q3):
    d['receita'] = pd.to_numeric(d['receita'], errors='coerce').fillna(0)
    d['custo_rateado'] = pd.to_numeric(d['custo_rateado'], errors='coerce').fillna(0)
    d['rz'] = [raiz(b or p) for b, p in zip(d.get('pep_base', d.pep), d.pep)]

fd = q2.fonte_dados.astype(str)
ilha = (q2.nome_cliente.astype(str) == 'REALOCFIN') | fd.str.startswith('Ajuste rateio')
if TRI == 'Q2':
    pool_m = ((q2.fonte == 'Base Unificada Q2') & (q2.classificacao == 'custo') & (q2.custo_rateado != 0) & ~ilha) | \
             (q2.fonte.isin(['CLTs', 'PJs']) & (q2.billable_category == 'billable') & q2.nome_cliente.isna() & (q2.custo_rateado != 0))
else:
    # Q3: as linhas CLT/PJ da carga do P&L jul-set, rateadas em 26/11 (julho pelo racional, TDM pela receita da BU)
    pool_m = q2.fonte.isin(['CLTs', 'PJs']) & fd.str.contains('rateio Q3 SAP 26.11', regex=False) & (q2.custo_rateado != 0) & ~ilha
    # setembro: a Central de set e' a extracao de 28/09, parcial (~107 mil h pendentes) e o Orange devolve 403
    # para extrair de novo -> em setembro so os TDMs que estavam na % da receita da BU (0h -> sem cliente)
    # 04/12: Central de set oficial e completa -> refaz setembro inteiro (inclui os TDMs refeitos em 03/12)
    pool_m = q2.fonte.isin(['CLTs', 'PJs']) & (fd.str.contains('rateio Q3 SAP 26.11', regex=False) | fd.str.contains('rateio Q3 pelas horas SAP (03/12)', regex=False)) & (q2.custo_rateado != 0) & ~ilha
pool = q2[pool_m].copy()
print(f'escopo: {len(pool)} linhas, R$ {pool.custo_rateado.sum():,.2f}')
print(pool.groupby('fonte').custo_rateado.agg(['size', 'sum']).round(2).to_string())


# PEP -> (cliente, BU, apuracao)
def moda(df, col):
    s = df[col].dropna().astype(str)
    s = s[~s.isin(['', 'nan', 'None'])]
    return s.mode().iloc[0] if len(s) else None


def mapa(df):
    m = {}
    for rz, g in df[df.rz != ''].groupby('rz'):
        m[rz] = (moda(g, 'nome_cliente'), moda(g, 'vertical'), moda(g, 'apuracao_manual'))
    return m


M = [mapa(q2[(q2.receita != 0) & ~ilha]), mapa(pool), mapa(q2[(q2.custo_rateado != 0) & ~ilha]),
     mapa(q3[q3.receita != 0]), mapa(q3[q3.custo_rateado != 0])]
# nome do cliente: no Q3 o custo ja usa os nomes do arquivo de rateio (GRUPO ELFA, DASA...): manter.
# BU e apuracao: sempre a receita do PEP primeiro (BU segue a receita)
MC = [M[1], M[0], M[2]] if TRI == 'Q3' else M[:3]
_ref_nomes = q2[(q2.receita != 0) & ~ilha] if TRI == 'Q2' else pool
NOMES_REF = set(_ref_nomes.nome_cliente.dropna().astype(str))


# nome do cliente no SAP -> nome padrao da base (aprendido dos WPs que ja tem cliente na base)
_alias = defaultdict(lambda: defaultdict(float))
for w, cs, h in zip(c.wp, c.Cliente, c.h + 1):
    t = M[0].get(raiz(w)) if M[0].get(raiz(w)) and M[0][raiz(w)][0] in NOMES_REF else None
    if t:
        _alias[npn(cs)][t[0]] += h
ALIAS = {k: max(v, key=v.get) for k, v in _alias.items()}
_vivos = q2[((q2.receita != 0) | (q2.custo_rateado != 0)) & ~ilha]
NOMES = sorted(NOMES_REF)
BU_CLI = {n: moda(g, 'vertical') for n, g in _vivos[_vivos.receita != 0].groupby('nome_cliente')}
APU_CLI = {n: moda(g, 'apuracao_manual') for n, g in _vivos[_vivos.receita != 0].groupby('nome_cliente')}


def nome_padrao(cs):
    k = npn(cs)
    if k in ALIAS:
        return ALIAS[k]
    t0 = [w for w in k.split() if len(w) >= 3][:1]
    hit = [n for n in NOMES if t0 and [w for w in npn(n).split() if len(w) >= 3][:1] == t0]
    return hit[0] if len(set(hit)) == 1 else str(cs)


def info_wp(wp, cli_sap, ref):
    rz = raiz(wp)
    cli = bu = apu = None
    for m in MC:
        if m.get(rz) and m[rz][0]:
            cli = m[rz][0]
            break
    for m in M:
        t = m.get(rz)
        if t:
            bu = bu or t[1]; apu = apu or t[2]
        if bu and apu:
            break
    if not cli:
        cli = str(cli_sap) if interno(wp) else nome_padrao(cli_sap)
    elif cli not in NOMES_REF and not interno(wp):
        # nome que veio de distrato / outro trimestre (FUTEBOLCARD SISTEMAS LTDA): padroniza
        cli = nome_padrao(cli)
    return cli, bu or BU_CLI.get(cli) or ref['vertical'], apu or APU_CLI.get(cli) or ref['apuracao_manual'] or 'NG'


# ---------------- rateio ----------------
CPF_DE = {n: cpf_de(n) for n in pool.nome_pessoa.unique()}
pool['cpf'] = pool.nome_pessoa.map(CPF_DE)
_cn = c.drop_duplicates('cpf').set_index('cpf')['Nome do Parceiro']
CASOU = pd.DataFrame([(n, cp, _cn.get(cp)) for n, cp in CPF_DE.items() if cp], columns=['nome_base', 'cpf', 'nome_sap'])
CASOU = CASOU[CASOU.nome_base.map(npn) != CASOU.nome_sap.map(npn)]
KEEP = ['fonte', 'periodo', 'empresa', 'nome_pessoa', 'tipos', 'categoria_bu', 'no_hierarquia', 'stream', 'agrupador',
        'area', 'macro_area', 'tipo_contrato', 'classificacao', 'billable_category']
novas, plano, fora = [], [], []
pool['classificacao'] = pool.classificacao.fillna('')
for (pk, per, fonte, _cl), g in pool.groupby([pool.cpf.fillna('nome:' + pool.nome_pessoa.map(npn)), 'periodo', 'fonte', 'classificacao']):
    tot = round(g.custo_rateado.sum(), 2)
    ref = g.loc[g.custo_rateado.abs().idxmax()]
    vert_pessoa = g.groupby('vertical', dropna=False).custo_rateado.sum().abs().idxmax()
    vert_pessoa = vert_pessoa if isinstance(vert_pessoa, str) else ref['vertical']
    if pk.startswith('nome:'):
        fora.append(dict(periodo=per, nome=ref.nome_pessoa, fonte=fonte, custo=tot, motivo='nao achado na Central (SAP)'))
        continue
    a = ap[(ap.cpf == pk) & (ap.per == per)].copy()
    if len(a):
        info = [info_wp(w, cs, ref) for w, cs in zip(a.wp, a.cli_sap)]
        a['cli'], a['bu'], a['apu'] = [x[0] for x in info], [x[1] for x in info], [x[2] for x in info]
        a['int'] = a.wp.map(interno)
        hc = a[~a['int']].groupby('cli').h.sum()
        alvo = set(hc[hc > 100].index)
        regra = '1. horas SAP'
        if alvo and not set(a.cli) <= alvo:
            a = a[a.cli.isin(alvo) & ~a['int']]
            regra = '2. >100h no cliente'
        a['custo'] = (tot * a.h / a.h.sum()).round(2)
        a.loc[a.custo.abs().idxmax(), 'custo'] += round(tot - a.custo.sum(), 2)
        dest = [(r.wp, raiz(r.wp), r.cli, r.bu, r.apu, r.custo, f'{regra}: {r.h:g}h de {a.h.sum():g}h no {r.wp}') for r in a.itertuples()]
    else:
        regra = '3. 0h no SAP -> sem cliente' + ('' if (pk, per) in cpfs_central else ' (fora da Central no mes)')
        dest = [(None, None, None, vert_pessoa, ref['apuracao_manual'] or 'NG', tot, regra)]
    # custo BR07 = Ecossistema (regra 15/09)
    if 'BR07' in str(ref.empresa):
        dest = [(w, rz, cl, bu, 'Ecossistema', v, why) for w, rz, cl, bu, apu, v, why in dest]
    # pessoa-mes que nao muda (mesmo cliente/BU/valor): fica como esta
    _ant = sorted((str(r.nome_cliente), str(r.vertical), round(r.custo_rateado)) for r in g.groupby(['nome_cliente', 'vertical'], dropna=False).custo_rateado.sum().reset_index().itertuples())
    _nov = pd.DataFrame([(str(cl), str(bu), v) for _, _, cl, bu, _, v, _ in dest], columns=['c', 'b', 'v']).groupby(['c', 'b']).v.sum().round().reset_index()
    if _ant == sorted((r.c, r.b, r.v) for r in _nov.itertuples()):
        continue
    base_fd = re.sub(r' \+ rateio Q3 SAP 26\.11 \([^)]*\)', '', str(ref.fonte_dados or ''))
    for wp, rz, cli, bu, apu, v, why in dest:
        y = {k: ref.get(k) for k in KEEP}
        y.update({'pep': wp, 'pep_base': rz, 'nome_cliente': cli, 'vertical': bu, 'apuracao_manual': apu,
                  'custo_rateado': round(float(v), 2), 'receita': None, 'horas': 0.0,
                  'fonte_dados': (base_fd + f' | {TAG}: {why}; total da pessoa no mes {tot:.2f}')[:500]})
        if fonte == 'CLTs':
            y['custo_gerencial_sap'] = abs(y['custo_rateado'])
        if fonte == 'PJs':
            y['valor_liquido'] = abs(y['custo_rateado'])
        novas.append(y)
    for r in g.itertuples():
        plano.append(dict(id=r.id, periodo=per, nome=r.nome_pessoa, fonte=fonte, cliente_antes=r.nome_cliente, bu_antes=r.vertical,
                          custo_antes=r.custo_rateado, regra=regra))

N = pd.DataFrame(novas); P = pd.DataFrame(plano); F = pd.DataFrame(fora)
mexe = pool[pool.id.isin(P.id)]
assert abs(N.custo_rateado.sum() - mexe.custo_rateado.sum()) < 0.05, (N.custo_rateado.sum(), mexe.custo_rateado.sum())

# ---------------- relatorio ----------------
pd.set_option('display.width', 250); pd.set_option('display.max_rows', 500)
print(f'\nlinhas substituidas: {len(P)} -> {len(N)} | custo {mexe.custo_rateado.sum():,.2f} (igual)')
print(P.groupby(['periodo', 'regra']).custo_antes.agg(['size', 'sum']).round(0).to_string())
if len(F):
    print(f'\nfica como esta (nao achado no SAP): {F.nome.nunique()} pessoas, R$ {F.custo.sum():,.2f}')
antes = mexe.assign(cli=mexe.nome_cliente.fillna('(sem cliente)')).groupby(['vertical', 'cli']).custo_rateado.sum()
depois = N.assign(cli=N.nome_cliente.fillna('(sem cliente)')).groupby(['vertical', 'cli']).custo_rateado.sum()
D = pd.concat([antes.rename('antes'), depois.rename('depois')], axis=1).fillna(0)
D['dif'] = D.depois - D.antes
print('\npor BU:'); print(D.groupby(level=0).sum().round(0).to_string())
print('\nmaiores mudancas por cliente:'); print(D[D.dif.abs() > 20000].sort_values('dif').round(0).to_string())
os.makedirs(OUT, exist_ok=True)
with pd.ExcelWriter(os.path.join(OUT, 'set_rateio_SAP_central0412_previa.xlsx')) as w:
    D.reset_index().rename(columns={'level_0': 'BU', 'level_1': 'Cliente'}).to_excel(w, sheet_name='Por cliente', index=False)
    N.to_excel(w, sheet_name='Linhas novas', index=False)
    P.to_excel(w, sheet_name='Linhas que saem', index=False)
    F.to_excel(w, sheet_name='Fica como esta', index=False)
pickle_path = os.path.join(OUT, 'set_rateio_sap_central0412.pkl')
pd.to_pickle(dict(N=N, P=P, F=F, D=D, CASOU=CASOU), pickle_path)
if not APPLY:
    print('\n--- DRY RUN: nada gravado ---')
    raise SystemExit(0)

assert set(N.periodo) == {'2026-09'} and set(P.periodo) == {'2026-09'}, 'so 2026-09 pode ser gravado'
BK_ANTES = os.path.join(BK_DIR, '_backup_set_rateio_sap_0412_antes.json')
BK_IDS = os.path.join(BK_DIR, '_backup_set_rateio_sap_0412_ids.json')
assert not os.path.exists(BK_ANTES) and not os.path.exists(BK_IDS), 'backup de 04/12 ja existe: nao sobrescrever'
ids = [int(x) for x in P.id]
bk = []
for i in range(0, len(ids), 200):
    bk += httpx.get(f'{url}/rest/v1/nova_base', headers=H, params={'select': '*', 'id': f'in.({",".join(map(str, ids[i:i+200]))})'}, timeout=120).json()
assert len(bk) == len(ids)
json.dump(bk, open(BK_ANTES, 'w', encoding='utf-8'), ensure_ascii=False, default=str)
UP, NOW = str(uuid.uuid4()), datetime.datetime.now(datetime.timezone.utc).isoformat()
cols = sorted({k for y in novas for k in y})
rows = [{**{k: y.get(k) for k in cols}, 'upload_id': UP, 'uploaded_at': NOW} for y in novas]
novos = []
for i in range(0, len(rows), 200):
    z = httpx.post(f'{url}/rest/v1/nova_base', headers={**H, 'Prefer': 'return=representation'}, json=rows[i:i + 200], timeout=300)
    assert z.status_code in (200, 201), z.text[:300]
    novos += [q['id'] for q in z.json()]
for i in range(0, len(ids), 200):
    z = httpx.delete(f'{url}/rest/v1/nova_base', headers=H, params={'id': f'in.({",".join(map(str, ids[i:i+200]))})'}, timeout=300)
    assert z.status_code in (200, 204), z.text[:200]
json.dump({'upload_id': UP, 'inseridos': novos, 'apagados': ids}, open(BK_IDS, 'w'), indent=1)
print(f'OK: apagadas {len(ids)}, inseridas {len(novos)} | upload {UP}')
