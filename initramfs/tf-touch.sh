# Optional input. A missing or rejected module must not block Debian.
if [ "$("$BB" uname -r)" = 7.3.7-gts9wifi ]; then
    "$BB" insmod /fts1ba90a.ko || echo 'Tab S9: touchscreen module unavailable'
fi
