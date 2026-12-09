# -*- coding: utf-8 -*-
"""Correcoes Health Q3 confirmadas em 09/12/26 (Amanda: "pode subir e gravar o que ja sabemos que tem que ser corrigido").

1. J&J e Bunzl AGOSTO/26: faltavam no dash e no P&L. Fonte: Financial Controls,
   Clientes\\Viviane Rocha\\Fechamento ecommerce\\Projecao Financeira E-Commerce 2026.xlsm, aba Ago
   (linhas "Total Geral" 53 e 36). Notas SAP confirmam: J&J 90008892/93/94 de 08/09 = 79.482,57;
   Bunzl 15.246 (nota de 05/10) + 3.000 labor (90008891 de 08/09) = 18.246.
   J&J BR02CLP000854 de agosto (18.473) NAO entra: sem nota e fora do controle.
2. TFSports JULHO/26: o P&L (1. Health L37) le a Base Receita a partir de abril (linha da Layza,
   R$ 71.787,05, BU Health, PEP BR02CLP000210); a carga jul-set trouxe a aba Play (R$ 53.342,80,
   BU Retail, sem PEP). Sai a linha da Play (id 126842), entra a da Base Receita.
3. Bunzl SETEMBRO/26: PEP errado no racional da Viviane (BR04CLP00017 / "N encontrei PEP").
   Pelas notas SAP o PEP e BR02CLP00081 (.1.1 fee, .1.2 labor). So o PEP muda; valor e BU iguais.
Uso: python _corrige_health_q3_0912.py [--apply]"""
import datetime, json, sys, uuid
import httpx
from _supabase_creds import load_creds

APPLY = '--apply' in sys.argv
url, key = load_creds()
H = {'apikey': key, 'Authorization': f'Bearer {key}', 'Content-Type': 'application/json'}
R = f'{url}/rest/v1/nova_base'

VIV = ('Financial Controls Clientes/Viviane Rocha/Fechamento ecommerce/Projecao Financeira E-Commerce 2026.xlsm '
       '(aba Ago, linha {lin} Total Geral)')
BASE = {'fonte': 'Base Receita (FP&A)', 'empresa': 'BR02 FCamara', 'vertical': 'BU Health',
        'billable_category': 'billable', 'apuracao_manual': 'Ecossistema'}
INS = [
    dict(BASE, periodo='2026-08', pep='BR02CLP00083.1.1', pep_base='BR02CLP00083', nome_cliente='JOHNSON&JOHNSON',
         tipos='Fee', receita=74276.46, gross_revenue=79482.57,
         fonte_dados=VIV.format(lin=53) + ' | notas SAP 90008892/93/94 de 08/09 = 79.482,57 | correcao 09/12'),
    dict(BASE, periodo='2026-08', pep='BR02CLP00081.1.1', pep_base='BR02CLP00081', nome_cliente='BUNZL',
         tipos='Fee', receita=17050.89, gross_revenue=18246.00,
         fonte_dados=VIV.format(lin=36) + ' | notas SAP 15.246 (05/10) + 3.000 labor 90008891 (08/09) | correcao 09/12'),
    dict(BASE, periodo='2026-07', pep='BR02CLP000210.0.1', pep_base='BR02CLP000210', nome_cliente='Track&Field',
         tipos='Fee', receita=71787.05, gross_revenue=76818.67,
         fonte_dados=('Financial Controls BR02 07.Julho/Layza/RacFinancial.Julho26_Layza.xlsx (Fee_WIP) = P&L set26 04.12 '
                      'Base Receita linha 3094, lida por 1. Health L37 | substitui a linha da aba Play (id 126842) | correcao 09/12')),
]
DEL = [126842]
UPD = {125921: {'pep': 'BR02CLP00081.1.1', 'pep_base': 'BR02CLP00081'},
       126158: {'pep': 'BR02CLP00081.1.2', 'pep_base': 'BR02CLP00081'}}

# Guardas: nao duplicar e conferir que as linhas a mexer sao as esperadas
for y in INS:
    ja = httpx.get(R, headers=H, timeout=60, params={'select': 'id,receita,fonte', 'periodo': f'eq.{y["periodo"]}',
                   'pep': f'like.{y["pep_base"]}*', 'fonte': 'neq.Budget', 'receita': 'neq.0'}).json()
    assert not ja, ('ja existe', y['periodo'], y['pep'], ja)
alvo = httpx.get(R, headers=H, timeout=60, params={'select': '*', 'id': f'in.({",".join(map(str, DEL + list(UPD)))})'}).json()
by = {r['id']: r for r in alvo}
assert by[126842]['fonte'] == 'Play' and abs(by[126842]['receita'] - 53342.8) < 0.01 and by[126842]['nome_cliente'] == 'Track&Field'
assert by[125921]['nome_cliente'] == 'BUNZL' and by[125921]['pep'] == 'BR04CLP00017.1.1' and by[125921]['periodo'] == '2026-09'
assert by[126158]['nome_cliente'] == 'BUNZL' and by[126158]['pep'] == 'Ñ encontrei PEP' and by[126158]['periodo'] == '2026-09'

for y in INS:
    print('INSERE', y['periodo'], y['nome_cliente'], y['pep'], y['vertical'], y['receita'])
for i in DEL:
    print('APAGA ', i, by[i]['periodo'], by[i]['nome_cliente'], by[i]['vertical'], by[i]['receita'])
for i, u in UPD.items():
    print('ALTERA', i, by[i]['periodo'], by[i]['nome_cliente'], by[i]['pep'], '->', u['pep'])
if not APPLY:
    raise SystemExit('--- DRY RUN ---')

UP, NOW = str(uuid.uuid4()), datetime.datetime.now(datetime.timezone.utc).isoformat()
bk = {'upload_id': UP, 'apagados': [by[i] for i in DEL], 'antes_update': [by[i] for i in UPD]}
json.dump(bk, open('_backup_corrige_health_q3_0912.json', 'w', encoding='utf-8'), ensure_ascii=False, indent=1, default=str)
z = httpx.post(R, headers={**H, 'Prefer': 'return=representation'},
               json=[dict(y, upload_id=UP, uploaded_at=NOW) for y in INS], timeout=120)
assert z.status_code in (200, 201), z.text[:300]
bk['inseridos'] = [r['id'] for r in z.json()]
json.dump(bk, open('_backup_corrige_health_q3_0912.json', 'w', encoding='utf-8'), ensure_ascii=False, indent=1, default=str)
for i, u in UPD.items():
    z = httpx.patch(R, headers={**H, 'Prefer': 'return=representation'}, params={'id': f'eq.{i}'}, json=u, timeout=60)
    assert z.status_code in (200, 204) and len(z.json()) == 1, z.text[:300]
for i in DEL:
    z = httpx.delete(R, headers={**H, 'Prefer': 'return=representation'}, params={'id': f'eq.{i}'}, timeout=60)
    assert z.status_code in (200, 204) and len(z.json()) == 1, z.text[:300]
print('OK inseridos', bk['inseridos'], '| apagados', DEL, '| alterados', list(UPD), '| upload_id', UP)
