cd ~/arena
for pid in $(ps -u stadymoon -o pid=,args= | awk '$2=="bash" && $3=="./chain11.sh" {print $1}'); do
  sid=$(ps -o sid= -p $pid | tr -d " "); echo "stop chain11 session $sid"; kill -- -$sid 2>/dev/null; done
sleep 3
for pid in $(ps -u stadymoon -o pid=,args= | awk '/server.py/ && /runs\/OWN\// {print $1}'); do kill $pid; done
sleep 2
echo stopped > chain11.done
nvidia-smi --query-gpu=index,memory.used --format=csv,noheader
