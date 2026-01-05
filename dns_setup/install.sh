#!/bin/bash

# Root yetkisi kontrolü
if [ "$EUID" -ne 0 ]; then
  echo "Lütfen root olarak çalıştırın"
  exit
fi

echo "AlmaLinux için BIND (Named) DNS Sunucusu Kuruluyor..."

# Paketleri yükle (dnf kullanılıyor)
echo "Paketler yükleniyor..."
dnf install -y bind bind-utils

# Mevcut konfigürasyonu yedekle
if [ -f /etc/named.conf ]; then
    cp /etc/named.conf /etc/named.conf.backup
    echo "Mevcut konfigürasyon yedeklendi: /etc/named.conf.backup"
fi

# Konfigürasyon dosyalarını kopyala
echo "Konfigürasyon dosyaları kopyalanıyor..."
cp named.conf /etc/named.conf
cp sisteknik.com.zone /var/named/sisteknik.com.zone

# İzinleri ayarla (AlmaLinux'ta kullanıcı 'named'dir)
echo "İzinler ayarlanıyor..."
chown root:named /etc/named.conf
chmod 640 /etc/named.conf
chown named:named /var/named/sisteknik.com.zone
chmod 640 /var/named/sisteknik.com.zone

# Konfigürasyonu kontrol et
echo "Konfigürasyon kontrol ediliyor..."
named-checkconf
if [ $? -eq 0 ]; then
    echo "named.conf sözdizimi doğru."
else
    echo "named.conf hatası!"
    exit 1
fi

named-checkzone sisteknik.com /var/named/sisteknik.com.zone
if [ $? -eq 0 ]; then
    echo "Zone dosyası doğru."
else
    echo "Zone dosyası hatası!"
    exit 1
fi

# Firewall ayarları (Eğer firewalld çalışıyorsa)
if systemctl is-active --quiet firewalld; then
    echo "Firewall ayarları yapılıyor..."
    firewall-cmd --permanent --add-service=dns
    firewall-cmd --reload
fi

# Servisi yeniden başlat
echo "Named servisi başlatılıyor..."
systemctl enable named
systemctl restart named

echo "---------------------------------------------------"
echo "KURULUM TAMAMLANDI!"
echo "---------------------------------------------------"
echo "Alan adı kayıt firmanızın panelinden (GoDaddy, Namecheap vb.)"
echo "Nameserver (NS) ayarlarını şu şekilde güncelleyin:"
echo ""
echo "NS1: ns1.sisteknik.com -> 212.154.77.35"
echo "NS2: ns2.sisteknik.com -> 212.154.77.35"
