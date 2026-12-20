sudo ./cluster.sh hubctl vm list > /tmp/registry.txt
for node in $(sudo ./cluster.sh hubctl nodes | awk '$1 == "hub" || $1 ~ /^hv/ {print $1}'); do
  sudo ./cluster.sh hubctl exec "$node" lab-guest list 2>/dev/null | awk -v node="$node" '$2 == "tenant-paas" {print node, $1}'
done | while read node guest; do
  if awk -v g="$guest" -v n="$node" '$1 == g && $3 == n {found=1} END {exit !found}' /tmp/registry.txt; then
    echo "keep      $guest on $node"
  else
    echo "LEFTOVER  $guest on $node"
  fi
done

echo 'Run on a leftover: sudo ./cluster.sh hubctl exec $node lab-guest del $guest"'