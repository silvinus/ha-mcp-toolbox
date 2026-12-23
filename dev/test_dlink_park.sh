#!/bin/bash
# Tries dlink-park on a fake NAS made of plain folders. Never talks to the real one.
here=$(cd "$(dirname "$0")" && pwd); work=$(mktemp -d); bad=0
SH=${1:-dash}
new() {
    local d c
    N=$work/$1; mkdir -p $N/{usr/sbin,usr/local/modules/files,usr/local/config,tmp,bin} $N/sys/fs/ext4/{sda2,sda4} $N/sys/block/sda/{sda2,sda4} $N/proc/sys/net/ipv4/route
    for d in sda2 sda4; do echo "  10 0 500 1 20 0 700 5 0 9 9" > $N/sys/block/sda/$d/stat; done
    echo 64 > $N/proc/sys/net/ipv4/ip_default_ttl; echo > $N/proc/sys/net/ipv4/route/flush; echo x > $N/usr/local/upload
    echo "PROJECT_FEATURE_MCU_CHIP_WT693P=1" > $N/usr/local/modules/files/project_features
    for c in kill_running_process sync umount up_send_ctl; do printf '#!/bin/sh\necho "%s $*" >> %s/log\n' $c $N > $N/usr/sbin/$c; done
    printf '#!/bin/sh\necho "sleep $* ttl=$(cat %s/proc/sys/net/ipv4/ip_default_ttl)" >> %s/log\n[ -f %s/onsleep$1 ] && . %s/onsleep$1\nexit 0\n' $N $N $N $N > $N/usr/sbin/sleep
    printf '#!/bin/sh\necho "umount_dev.sh $*" >> %s/log\n. %s/release\n' $N $N > $N/usr/sbin/umount_dev.sh
    echo "rmdir $N/sys/fs/ext4/sda2 $N/sys/fs/ext4/sda4" > $N/release
    printf '#!/bin/sh\n[ $2 = /bin/cat ] && exec cat $1$3\necho chroot >> %s/log\nshift; s=$1; f=$2; shift 2; exec %s "%s$f" "$@"\n' $N "$SH" $N > $N/usr/sbin/chroot
    chmod +x $N/usr/sbin/*
    sed -e "s|^export PATH=.*|export PATH=$N/usr/sbin:/usr/bin:/bin|" -e "s|^system=.*|system=$N|" -e "s|^root=\$|root=$N|" "$here/../phototheque/nas/dlink-park" > $N/park; touch $N/log
}
go() { out=$($SH $N/park "$@" 2>&1); code=$?; }
log() { tr '\n' '|' < $N/log; }
ok() { if [ "$2" = "$3" ]; then echo "ok    $1"; else echo "RATE  $1"; echo "   attendu: $3"; echo "   obtenu : $2"; bad=1; fi; }
S='chroot|sleep 1 ttl=64|kill_running_process |sync |umount_dev.sh all|umount '
OFF='up_send_ctl DeviceShutdown 0|'
start() { echo "$S$N/usr/local/config|sleep 1 ttl=64|"; }

new normal; go;      ok "disque libéré : signal, puis arrêt normal si personne ne coupe" "$(log)" "$(start)sleep 10 ttl=64|sleep 600 ttl=99|$OFF"
ok "  routes vidées et lien retiré" "$(cat $N/proc/sys/net/ipv4/route/flush)$([ -e $N/usr/local/upload ] && echo lien)" "1"
new differe; echo : > $N/release; go; ok "démontage différé (les 2 encore tenus) : jamais de signal" "$(log)" "$(start)$OFF"
for d in sda2 sda4; do new un$d; echo "rmdir $N/sys/fs/ext4/$d" > $N/release; go; ok "seul $d libéré : jamais de signal" "$(log)" "$(start)$OFF"; done
new ecrit; echo "echo '10 0 500 1 21 0 708 5 0 9 9' > $N/sys/block/sda/sda2/stat" > $N/onsleep10; go; ok "écriture pendant l'attente : jamais de signal" "$(log)" "$(start)sleep 10 ttl=64|$OFF"
new vol; echo "10 0 500 1 20 0 700 5 1 9 9" > $N/sys/block/sda/sda4/stat; go; ok "écriture en cours : jamais de signal" "$(log)" "$(start)$OFF"
new volapres; echo "echo '10 0 500 1 20 0 700 5 2 9 9' > $N/sys/block/sda/sda2/stat" > $N/onsleep10; go; ok "écriture commencée pendant l'attente : jamais de signal" "$(log)" "$(start)sleep 10 ttl=64|$OFF"
new remonte; echo "mkdir $N/sys/fs/ext4/sda2" > $N/onsleep10; go; ok "disque remonté pendant l'attente : jamais de signal" "$(log)" "$(start)sleep 10 ttl=64|$OFF"
new compteur; echo "rm $N/sys/block/sda/sda2/stat; rmdir $N/sys/fs/ext4/*" > $N/release; go; ok "compteur illisible : jamais de signal" "$(log)" "$(start)$OFF"
new plante; echo "rmdir $N/sys/fs/ext4/*; exit 3" > $N/release; go; ok "outil D-Link en erreur mais disque libéré : signal" "$(log)" "$(start)sleep 10 ttl=64|sleep 600 ttl=99|$OFF"
new verif; go --check; ok "--check ne lance rien" "$out$(log)" "ready"
new faute; go --chek; ok "faute de frappe : refus, rien lancé" "$code$(log)" "2"
new deux; go -n x; ok "deux options : refus, rien lancé" "$code$(log)" "2"
refuse() { go; ok "$1 : refus, rien lancé" "$out$(log)" "refused: $2"; }
new r1; rm $N/usr/sbin/up_send_ctl; refuse "outil manquant" "no up_send_ctl"
new r2; echo "PROJECT_FEATURE_MCU_CHIP_WT693P=0" > $N/usr/local/modules/files/project_features; refuse "autre puce" "other chip"
new r3; rmdir $N/sys/fs/ext4/sda4; refuse "disque pas suivi par le noyau" "sda4 not listed by the kernel"
new r4; rm $N/sys/block/sda/sda2/stat; refuse "pas de compteur" "no counters for sda2"
new r5; rm $N/proc/sys/net/ipv4/ip_default_ttl; refuse "pas de réglage de signal" "no ttl setting"
new r6; mkdir $N/tmp/dlink-park.lock; refuse "déjà en cours" "already running"
rm -rf "$work"; [ $bad = 0 ] && echo "TOUT EST BON ($SH)" || echo "ÉCHECS ($SH)"; exit $bad
