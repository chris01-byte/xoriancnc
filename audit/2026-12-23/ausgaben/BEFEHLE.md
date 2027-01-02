# Welcher Befehl hat welche Ausgabe erzeugt?

Die Skripte liegen in [`../skripte/`](../skripte/). Python-Skripte liefen unter Ubuntu 26.04 als
`.venv/bin/python ~/pruefung/<Skript> <Argumente>`, jede LinuxCNC-Instanz in eigenen
Namensräumen (`../skripte/umgebung/lab.sh`). Browser-Skripte liefen mit `node` gegen den Dienst
aus `../skripte/browser/srv.sh`. Zeitangaben in eckigen Klammern sind Sekunden seit Versuchsbeginn.

| Ausgabe | Befehl | Gebraucht für |
|---|---|---|
| [`akt1.txt`](akt1.txt) | `s_akt.py fehlstart` | B-55 |
| [`akt2.txt`](akt2.txt) | `s_akt.py doppelt` | B-55 |
| [`akt3.txt`](akt3.txt) | `s_akt.py gleichzeitig` | Abschnitt 4, 5 oder 8 |
| [`alles9.txt`](alles9.txt) | `s_stop.py alles9` | Abschnitt 4, 5 oder 8 |
| [`attr.txt`](attr.txt) | `e_attr.py` | B-15 |
| [`auto.txt`](auto.txt) | `e_auto.py` | B-25 |
| [`browser_ablauf.txt`](browser_ablauf.txt) | `browser/ablauf.js` | B-17, B-25, B-43 |
| [`browser_ausfall.txt`](browser_ausfall.txt) | `browser/ausfall.js` | B-44 |
| [`browser_editor.txt`](browser_editor.txt) | `browser/editor.js` | B-40 |
| [`browser_fallen_a.txt`](browser_fallen_a.txt) | `browser/fallen.js a` | B-16, B-17, B-42 |
| [`browser_fallen_b.txt`](browser_fallen_b.txt) | `browser/fallen.js b` | B-39, B-40 |
| [`browser_fallen_c.txt`](browser_fallen_c.txt) | `browser/fallen.js c` | B-43 |
| [`browser_frieren.txt`](browser_frieren.txt) | `browser/frieren.js` | B-10 |
| [`browser_laenge.txt`](browser_laenge.txt) | `browser/laenge.js` | B-41 |
| [`browser_tab.txt`](browser_tab.txt) | `browser/tab.js` | Abschnitt 4, 5 oder 8 |
| [`busy.txt`](busy.txt) | `e_busy.py` | B-27 |
| [`ci_entwurf.txt`](ci_entwurf.txt) | Schritte des Auftrags „service“ aus Abschnitt 8.5 in frischem Klon | Abschnitt 4, 5 oder 8 |
| [`ci_waechter.txt`](ci_waechter.txt) | `pytest -m linuxcnc --junitxml, dann ci_waechter.py` | B-59 |
| [`crash2.txt`](crash2.txt) | `e_crash2.py` | B-09 |
| [`crash_rtapi.txt`](crash_rtapi.txt) | `e_crash.py rtapi_app` | Abschnitt 4, 5 oder 8 |
| [`crash_task.txt`](crash_task.txt) | `e_crash.py milltask` | B-09 |
| [`d_fakes.txt`](d_fakes.txt) | `d_fakes.py` | B-12, B-13, B-33, B-34 |
| [`dprof.txt`](dprof.txt) | `d_profil.py` | B-45, B-52, B-65 |
| [`dry.txt`](dry.txt) | `e_dry.py` | B-18 |
| [`enul.txt`](enul.txt) | `e_eoffset.py nullpunkt` | Abschnitt 4, 5 oder 8 |
| [`enul2.txt`](enul2.txt) | `e_eoffset.py nullpunkt G43` | Abschnitt 4, 5 oder 8 |
| [`eoff1.txt`](eoff1.txt) | `e_eoffset.py eoffset einfach,G55` | Abschnitt 4, 5 oder 8 |
| [`eoff2.txt`](eoff2.txt) | `e_eoffset.py eoffset G53,G92` | Abschnitt 4, 5 oder 8 |
| [`eoff3.txt`](eoff3.txt) | `e_eoffset.py eoffset G28,G43` | Abschnitt 4, 5 oder 8 |
| [`eoff_falsche_reihenfolge.txt`](eoff_falsche_reihenfolge.txt) | `e_eoffset.py eoffset (erste Fassung: erst gezählt, dann freigegeben)` | Abschnitt 4, 5 oder 8 |
| [`estop.txt`](estop.txt) | `e_estop.py` | B-20, B-27, B-28 |
| [`fremd.txt`](fremd.txt) | `s_stop.py fremd` | B-09 |
| [`g591.txt`](g591.txt) | `s_g591.py` | B-10 |
| [`geo.txt`](geo.txt) | `d_geo.py` | B-06, B-32 |
| [`gil.txt`](gil.txt) | `e_gil.py` | B-02, B-03 |
| [`hal.txt`](hal.txt) | `s_akt.py hal` | B-37 |
| [`home_all.txt`](home_all.txt) | `e_homing3.py all 1.2 program.stop` | Abschnitt 4, 5 oder 8 |
| [`home_x.txt`](home_x.txt) | `e_homing3.py x 1.2 nichts` | B-07 |
| [`home_y.txt`](home_y.txt) | `e_homing3.py y 1.2 machine.disable` | Abschnitt 4, 5 oder 8 |
| [`homejog.txt`](homejog.txt) | `e_homejog.py` | Abschnitt 4, 5 oder 8 |
| [`homing2.txt`](homing2.txt) | `e_homing2.py` | Abschnitt 4, 5 oder 8 |
| [`ini.txt`](ini.txt) | `d_ini.py` | Abschnitt 4, 5 oder 8 |
| [`installation.txt`](installation.txt) | `apt-cache policy, install.sh --dry-run, git als root im Ordner eines anderen Benutzers` | B-48, B-49 |
| [`integrationstest_original_2.txt`](integrationstest_original_2.txt) | `pytest -m linuxcnc -k milestone_2` | Abschnitt 4, 5 oder 8 |
| [`integrationstest_original_4.txt`](integrationstest_original_4.txt) | `pytest -m linuxcnc -k milestone_4` | Abschnitt 4, 5 oder 8 |
| [`integrationstest_original_5.txt`](integrationstest_original_5.txt) | `pytest -m linuxcnc -k milestone_5` | Abschnitt 4, 5 oder 8 |
| [`integrationstest_original_9.txt`](integrationstest_original_9.txt) | `pytest -m linuxcnc -k milestone_9` | Abschnitt 4, 5 oder 8 |
| [`integrationstest_testkorrektur_2.txt`](integrationstest_testkorrektur_2.txt) | `pytest -p testkorrektur -m linuxcnc -k milestone_2` | Abschnitt 4, 5 oder 8 |
| [`integrationstest_testkorrektur_4.txt`](integrationstest_testkorrektur_4.txt) | `pytest -p testkorrektur -m linuxcnc -k milestone_4` | Abschnitt 4, 5 oder 8 |
| [`integrationstest_testkorrektur_5.txt`](integrationstest_testkorrektur_5.txt) | `pytest -p testkorrektur -m linuxcnc -k milestone_5` | Abschnitt 4, 5 oder 8 |
| [`integrationstest_testkorrektur_9.txt`](integrationstest_testkorrektur_9.txt) | `pytest -p testkorrektur -m linuxcnc -k milestone_9` | Abschnitt 4, 5 oder 8 |
| [`j_a.txt`](j_a.txt) | `s_jog.py abriss` | B-11 |
| [`j_b.txt`](j_b.txt) | `s_jog.py blockiert` | B-11 |
| [`j_n.txt`](j_n.txt) | `s_jog.py normal` | B-11 |
| [`j_s.txt`](j_s.txt) | `s_jog.py stocken` | B-12 |
| [`jogfolge.txt`](jogfolge.txt) | `e_jogfolge.py` | Abschnitt 4, 5 oder 8 |
| [`kill9.txt`](kill9.txt) | `s_stop.py kill9` | Abschnitt 4, 5 oder 8 |
| [`lan.txt`](lan.txt) | `s_lan.py` | B-35 |
| [`last.txt`](last.txt) | `s_slow.py last` | Abschnitt 4, 5 oder 8 |
| [`leiche.txt`](leiche.txt) | `s_stop.py leiche` | B-09 |
| [`len.txt`](len.txt) | `e_len.py` | B-04, B-32, B-63 |
| [`loop.txt`](loop.txt) | `s_loop.py endlos` | B-38 |
| [`loop_b.txt`](loop_b.txt) | `s_loop.py boegen` | B-38 |
| [`loop_g.txt`](loop_g.txt) | `s_loop.py gross` | B-44 |
| [`loop_r.txt`](loop_r.txt) | `s_loop.py rechnen` | B-11 |
| [`m0.txt`](m0.txt) | `e_m0.py` | B-14 |
| [`m6.txt`](m6.txt) | `e_m6.py` | B-15 |
| [`mesa-7i95_erzeugt.hal`](mesa-7i95_erzeugt.hal) | `--generate-only mit service/tests/fixtures/mesa-7i95.toml` | B-21 |
| [`mesa-7i95_erzeugt.ini`](mesa-7i95_erzeugt.ini) | `--generate-only mit service/tests/fixtures/mesa-7i95.toml` | B-21 |
| [`mgate.txt`](mgate.txt) | `m_gate.py` | B-22 |
| [`mh_g.txt`](mh_g.txt) | `m_home.py gegenprobe` | B-08 |
| [`mh_n.txt`](mh_n.txt) | `m_home.py normal` | B-45 |
| [`mh_o.txt`](mh_o.txt) | `m_home.py ohne` | B-08 |
| [`ml_h.txt`](ml_h.txt) | `m_load.py ohne_hm2` | B-26, B-50 |
| [`ml_m.txt`](ml_m.txt) | `m_load.py mit_motmod` | B-26 |
| [`ml_o.txt`](ml_o.txt) | `m_load.py original` | B-26 |
| [`mmisc.txt`](mmisc.txt) | `m_misc.py` | B-21, B-46 |
| [`modbus.txt`](modbus.txt) | `d_modbus.py` | Abschnitt 4, 5 oder 8 |
| [`mp_k.txt`](mp_k.txt) | `m_probe.py kante` | B-02, B-03 |
| [`mp_l.txt`](mp_l.txt) | `m_probe.py laenge` | B-05 |
| [`mp_r.txt`](mp_r.txt) | `m_probe.py relativ` | B-02, B-32 |
| [`msg.txt`](msg.txt) | `e_msg.py` | B-18 |
| [`mstep.txt`](mstep.txt) | `m_step.py` | B-21 |
| [`mutanten.txt`](mutanten.txt) | `mutanten.py (eigene Kopie des Repositorys)` | B-04, B-60 |
| [`n_abheben.txt`](n_abheben.txt) | `nachstellen.py abheben` | B-01 |
| [`n_pause.txt`](n_pause.txt) | `nachstellen.py pause` | B-14 |
| [`n_probelauf.txt`](n_probelauf.txt) | `nachstellen.py probelauf` | B-01 |
| [`n_werkzeug.txt`](n_werkzeug.txt) | `nachstellen.py werkzeug` | B-15 |
| [`offs.txt`](offs.txt) | `s_offs.py` | B-29, B-30 |
| [`profilstart.txt`](profilstart.txt) | `s_profilstart.py` | B-31 |
| [`proxy.txt`](proxy.txt) | `s_proxy.py` | B-35 |
| [`put.txt`](put.txt) | `s_put.py` | B-14, B-36, B-47 |
| [`put2.txt`](put2.txt) | `s_put2.py` | B-14 |
| [`pv1.txt`](pv1.txt) | `s_prev.py g17,g18g19,helix,zoll` | B-61 |
| [`pv2.txt`](pv2.txt) | `s_prev.py g92,wcs,rot,sub` | Abschnitt 4, 5 oder 8 |
| [`pv3.txt`](pv3.txt) | `s_prev.py g43 flush` | Abschnitt 4, 5 oder 8 |
| [`pv4.txt`](pv4.txt) | `s_prev.py helix` | Abschnitt 4, 5 oder 8 |
| [`pv5.txt`](pv5.txt) | `s_prev.py g41,g28 nur0` | Abschnitt 4, 5 oder 8 |
| [`pv6.txt`](pv6.txt) | `s_prev.py g28 nur0` | Abschnitt 4, 5 oder 8 |
| [`r1.txt`](r1.txt) | `e_run.py home` | B-07 |
| [`r2.txt`](r2.txt) | `e_run.py mode_teleop` | B-07 |
| [`r3.txt`](r3.txt) | `e_run.py mode_teleop_home` | B-07 |
| [`r4.txt`](r4.txt) | `e_run.py teleop_home` | B-07 |
| [`rest.txt`](rest.txt) | `d_rest.py` | B-54, B-56 |
| [`rest2.txt`](rest2.txt) | `e_rest2.py` | Abschnitt 4, 5 oder 8 |
| [`schemata.txt`](schemata.txt) | `Paket außerhalb des Repositorys installiert, alle elf Schemata angefordert` | B-58 |
| [`schnellstart_ohne_ui.txt`](schnellstart_ohne_ui.txt) | `python -m xoriand --profile profiles/sim.toml ohne gebaute Oberfläche` | B-61 |
| [`sec.txt`](sec.txt) | `s_sec.py` | B-19, B-37 |
| [`seq1.txt`](seq1.txt) | `e_seq.py 5,6,3` | B-52 |
| [`seq2.txt`](seq2.txt) | `e_seq.py 2,2,0` | B-52 |
| [`single.txt`](single.txt) | `e_single.py` | B-62 |
| [`slow.txt`](slow.txt) | `s_slow.py haengt` | B-33 |
| [`soft.txt`](soft.txt) | `e_soft.py` | B-57 |
| [`t2a.txt`](t2a.txt) | `e_t2.py heute` | Abschnitt 4, 5 oder 8 |
| [`t2b.txt`](t2b.txt) | `e_t2.py berichtigt` | B-15 |
| [`tt.txt`](tt.txt) | `e_tt.py` | B-63 |
| [`tt2.txt`](tt2.txt) | `e_tt2.py` | B-63 |
| [`vb01.txt`](vb01.txt) | `e_vb01_02.py nur_vb02` | B-23 |
| [`vb02.txt`](vb02.txt) | `e_vb01_02.py nur_vb01` | B-24 |
| [`z10.txt`](z10.txt) | `s_stop.py zyklen` | Abschnitt 4, 5 oder 8 |
| [`zero.txt`](zero.txt) | `s_zero.py` | B-29 |
| [`zusagen.txt`](zusagen.txt) | `load_profile auf profiles/uhpc-mill.toml; Start mit bind_address 0.0.0.0` | Abschnitt 4, 5 oder 8 |
