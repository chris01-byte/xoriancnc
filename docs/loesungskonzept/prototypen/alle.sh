#!/bin/bash
# Alle Prototypen nacheinander in Gruppen; "pl NAME SKRIPT ARGS" startet je einen Lauf in eigenen Namensräumen (siehe Anhang des Konzepts)
gruppe() { while [ $# -gt 0 ]; do (T=${T:-85} pl $1 $2 &); shift 2; done; }
case $1 in
 1) gruppe P01_start_zyklen "p_start.py zyklen" P01_start_nach_absturz "p_start.py hart" P02_task_tot "p_wachhund.py task_tot" P02_task_haengt "p_wachhund.py task_haengt" P02_maschine_tot "p_wachhund.py maschine_tot" ;;
 2) gruppe P02_maschine_haengt "p_wachhund.py maschine_haengt" P02_service_tot "p_wachhund.py service_tot" P02_stopp "p_wachhund.py stopp" P03_totmann "p_totmann.py" P05_werkzeugwechsel "p_wechsel.py" ;;
 3) gruppe P04_zustand_programme "p_zustand.py programme" P04_zustand_pause "p_zustand.py pause" P04_zustand_stoerung "p_zustand.py stoerung" P04_zustand_einzeln "p_zustand.py einzeln" P06_lebenszeichen "p_ruf.py" ;;
 4) gruppe P07_antasten_kanten "p_antasten.py kanten" P07_antasten_ecken "p_antasten.py zyklen" P07_antasten_bohrung "p_antasten.py bohrung" P07_antasten_laenge "p_antasten.py laenge" P07_antasten_abbruch "p_antasten.py abbruch" ;;
 5) gruppe P08_probelauf_1 "p_probelauf.py arten1" P08_probelauf_2 "p_probelauf.py arten2" P08_probelauf_stoerfaelle "p_probelauf.py stoerfaelle" P08_probelauf_versatz "p_probelauf.py versatz" P09_nullpunkt "p_nullpunkt.py" ;;
 6) gruppe P10_referenz "p_referenz.py" P11_vorschau "p_vorschau.py" P12_dateien "p_dateien.py" P13_mesa_7i95 "p_mesa.py 7i95" P13_mesa_7i76e "p_mesa.py 7i76e" ;;
 7) gruppe P02_unter_last "p_wachhund.py last" P02_task_tot_schnell "p_wachhund.py task_tot 3000" P02_stopp_leiter "p_leiter.py" P13_mesa_profile "p_mesa.py 7i95 profile" ;;
esac
