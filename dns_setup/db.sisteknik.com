;
; BIND data file for sisteknik.com
;
$TTL    604800
@       IN      SOA     ns1.sisteknik.com. admin.sisteknik.com. (
                              2         ; Serial
                         604800         ; Refresh
                          86400         ; Retry
                        2419200         ; Expire
                         604800 )       ; Negative Cache TTL
;
@       IN      NS      ns1.sisteknik.com.
@       IN      NS      ns2.sisteknik.com.
@       IN      A       212.154.77.35
ns1     IN      A       212.154.77.35
ns2     IN      A       212.154.77.35
www     IN      A       212.154.77.35
mail    IN      A       212.154.77.35
