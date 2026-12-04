# -*- coding: utf-8 -*-
"""Gera vertical_cliente_q1_congelada.json: a BU que a regra '1 cliente = 1 BU' (etapa 3 de
main._aplicar_vertical_por_pep) aplica HOJE nas linhas do Q1/26 sem BU explicita.
Rodar UMA vez, antes de qualquer carga que mude a moda (04/12/26: antes de gravar o rateio de set/26).
Uso: python _gera_q1_bu_congelada.py"""
import json, os, sys
os.environ.setdefault('SECRET_KEY', 'dbg-readonly'); os.environ.setdefault('ALLOWED_ORIGINS', '*')
os.environ['CAPTURA_Q1_BU'] = '1'
from _supabase_creds import load_creds
load_creds()
import main
main._cache['nova_base'] = None
main._get_nova_base()
cap = dict(sorted(main._CAPTURA_Q1_BU.items()))
dst = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'vertical_cliente_q1_congelada.json')
if os.path.exists(dst) and '--sobrescrever' not in sys.argv:
    raise SystemExit(f'{dst} ja existe (use --sobrescrever so se tiver certeza)')
with open(dst, 'w', encoding='utf-8') as f:
    json.dump(cap, f, ensure_ascii=False, indent=1)
print(f'{len(cap)} clientes do Q1 com BU congelada -> {dst}')
