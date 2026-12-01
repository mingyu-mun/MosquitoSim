for pid in $(ps -u stadymoon -o pid=,args= | awk '$2=="bash" && $3=="./chain13.sh" {print $1}'); do
  sid=$(ps -o sid= -p $pid | tr -d " "); echo "stop chain13 session $sid"; kill -- -$sid 2>/dev/null; done
