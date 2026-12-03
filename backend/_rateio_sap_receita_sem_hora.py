# -*- coding: utf-8 -*-
"""Pessoa-mes com 0h aprovadas no SAP mas com RECEITA no racional: o cliente recebe o custo das horas da receita
(custo do mes / horas uteis do mes x horas do racional); o resto fica sem cliente.
Regra da Amanda (03/12): "nesses casos que tem 0h aprovadas mas tem receita, lanca as horas proporcionais de custo,
ou seja, se tem 30h de receita, lanca 30h de custo".
Horas uteis = o que o SAP aprova num mes cheio: abr 160, mai 160, jun 168, jul 184.
Horas da receita: racional citado em cada caso (Q2 extraido em scratchpad/h6; jul = Base Receita (FP&A)).
Uso: python _rateio_sap_receita_sem_hora.py [--apply]"""
import datetime, json, re, sys, uuid
import httpx
from _supabase_creds import load_creds

APPLY = '--apply' in sys.argv
url, key = load_creds()
H = {'apikey': key, 'Authorization': f'Bearer {key}', 'Content-Type': 'application/json'}
UTEIS = {'2026-04': 160, '2026-05': 160, '2026-06': 168, '2026-07': 184, '2026-08': 168, '2026-09': 168}
# (periodo, nome_pessoa como esta na base, [(raiz do PEP da receita, horas, origem)])
CASOS = [
    ('2026-04', 'EDUARDO EMANUEL JORGE MENONCELLO', [('BR02CLP00180', 160, 'Geral abr l.ITSSEG')]),
    ('2026-04', 'Pedro Henrique Vieira dos Santos', [('BR02CLP00035', 76, 'RacFinancial_Abril.26 Priscila (Klabin)')]),
    ('2026-04', 'Marcus Vinicius Bordin de Souza', [('BR02CLP00107', 176, 'Geral abr (Renner)')]),
    ('2026-04', 'Jonhny  Dias Dos Santos', [('BR02CLP00131', 32, 'Geral abr (Glazed/AmPm)')]),
    ('2026-05', 'Marcus Vinicius Bordin de Souza', [('BR02CLP00107', 160, 'Geral mai (Renner)')]),
    ('2026-05', 'Jhonatan Grymuza', [('BR02CLP000110', 80, 'RacFinancial_Maio 26 Priscila (MRS)')]),
    ('2026-05', 'THIAGO WILLIAN GIRALDES', [('BR02CLP000600', 70, 'Geral mai (Blesstrade)'), ('BR02CLP000110', 26, 'RacFinancial_Maio 26 Priscila (MRS)')]),
    ('2026-05', 'Caio Cezar Barbosa da Silva Batista', [('BR09CLP00081', 8, 'RacFinancial_Maio.26 - Next (BTG)')]),
    ('2026-06', 'Paulo Henrique dos Santos', [('BR02CLP00107', 168, 'RacFinancial_Junho.26 Juliana (Renner)')]),
    ('2026-06', 'Marcelo Camargos da Silva Júnior', [('BR02CLP00106', 176, 'RacFinancial_Junho.26 Diego (Coop.)')]),
    ('2026-06', 'Pedro Ivo Brandao Do Amaral', [('BR02CLP00039', 168, 'RacFinancial_Junho.26 Juliana (Raia)')]),
    ('2026-07', 'MARCO ANTONIO MEDEIROS BRAGA', [(None, 168, 'Base Receita (FP&A) jul (Casas Bahia)')]),
]


def raiz(p):
    return str(p or '').split('.')[0].strip().upper()


def g(params):
    return httpx.get(f'{url}/rest/v1/nova_base', headers=H, params=params, timeout=60).json()


plano, ins, bk = [], [], []
for per, nome, recs in CASOS:
    rows = g({'select': '*', 'periodo': f'eq.{per}', 'nome_pessoa': f'ilike.{nome}'})
    sem = [r for r in rows if r['nome_cliente'] is None and float(r['custo_rateado'] or 0) != 0
           and re.search(r'0h no SAP|\(Sem apontamento\)', r['fonte_dados'] or '')]
    assert len(sem) == 1, (per, nome, len(sem))
    s = sem[0]; bk.append(s)
    rec = [r for r in rows if float(r.get('receita') or 0) != 0]
    tot = float(s['custo_rateado']); hu = UTEIS[per]
    h_tot = sum(h for _, h, _ in recs)
    fat = min(h_tot, hu) / hu
    partes, acum = [], 0.0
    for i, (rz, h, orig) in enumerate(recs):
        r = next((x for x in rec if rz is None or raiz(x.get('pep_base') or x.get('pep')) == rz), None)
        if r is None and len(rec) == 1 and len(recs) == 1:
            r = rec[0]   # uma receita so no mes (ex.: Pedro/Klabin: base no BR02CLP000400, racional no BR02CLP00035)
        assert r, (per, nome, rz, [(x['nome_cliente'], x.get('pep')) for x in rec])
        v = round(tot * fat * h / h_tot, 2)
        partes.append((r, h, orig, v)); acum += v
    resto = round(tot - acum, 2)
    for r, h, orig, v in partes:
        y = {k: s.get(k) for k in s if k not in ('id', 'apuracao', 'upload_id', 'uploaded_at')}
        y.update({'nome_cliente': r['nome_cliente'], 'pep': r.get('pep'), 'pep_base': raiz(r.get('pep_base') or r.get('pep')),
                  'vertical': r.get('vertical') or s.get('vertical'), 'apuracao_manual': r.get('apuracao_manual') or s.get('apuracao_manual'),
                  'custo_rateado': v, 'horas': 0.0,
                  'fonte_dados': (re.sub(r' \| rateio Q[23] pelas horas SAP.*$', '', s['fonte_dados'] or '')
                                  + f' | 0h no SAP com receita (03/12): {h:g}h do racional ({orig}) de {hu}h uteis no mes; total da pessoa {tot:.2f}')[:500]})
        if s['fonte'] == 'CLTs':
            y['custo_gerencial_sap'] = abs(v)
        if s['fonte'] == 'PJs':
            y['valor_liquido'] = abs(v)
        ins.append(y)
    plano.append((per, nome, tot, h_tot, hu, [(p[0]['nome_cliente'], p[3]) for p in partes], resto, s['id'], s['fonte']))

for p in plano:
    print(f'{p[0]} {p[1]:38} custo {p[2]:>11,.2f} | {p[3]:g}h/{p[4]}h -> {p[5]} | sem cliente {p[6]:,.2f}')
print('total para clientes:', round(sum(v for p in plano for _, v in p[5]), 2))
if not APPLY:
    raise SystemExit('--- DRY RUN ---')
json.dump(bk, open('_backup_rateio_sap_receita_sem_hora.json', 'w', encoding='utf-8'), ensure_ascii=False, default=str)
UP, NOW = str(uuid.uuid4()), datetime.datetime.now(datetime.timezone.utc).isoformat()
for y in ins:
    y['upload_id'], y['uploaded_at'] = UP, NOW
z = httpx.post(f'{url}/rest/v1/nova_base', headers={**H, 'Prefer': 'return=representation'}, json=ins, timeout=120)
assert z.status_code in (200, 201), z.text[:300]
novos = [x['id'] for x in z.json()]
for per, nome, tot, h_tot, hu, partes, resto, sid, fonte in plano:
    s = next(b for b in bk if b['id'] == sid)
    patch = {'custo_rateado': resto,
             'fonte_dados': (s['fonte_dados'] + f' | receita sem hora SAP (03/12): {h_tot:g}h de {hu}h foram para o cliente; aqui fica o resto')[:500]}
    if fonte == 'CLTs':
        patch['custo_gerencial_sap'] = abs(resto)
    if fonte == 'PJs':
        patch['valor_liquido'] = abs(resto)
    if abs(resto) < 0.005:
        httpx.delete(f'{url}/rest/v1/nova_base', headers=H, params={'id': f'eq.{sid}'}, timeout=60).raise_for_status()
    else:
        httpx.patch(f'{url}/rest/v1/nova_base', headers=H, params={'id': f'eq.{sid}'}, json=patch, timeout=60).raise_for_status()
json.dump({'upload_id': UP, 'inseridos': novos}, open('_backup_rateio_sap_receita_sem_hora_ids.json', 'w'))
print('OK', len(novos), UP)
