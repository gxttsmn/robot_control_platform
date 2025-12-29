#!/bin/bash
# 脚本与对应延时（秒）——竖着写，一行一组
scripts_with_delay=(
    "rslidar_start.sh    2"
    # "merge_airy.sh       2"
    "rs_convert.sh       2"
    "imu_start.sh        2"
    "fastlio_start.sh    3"
    # "tfheartbeat.sh      2"
    "utmtransformer_start.sh  2"
    # "rtabmap_start.sh    3"
    "submap_car_start.sh    4"
    "frmax_start.sh      2"
    # "uwbfollow_start.sh  2"
)

for line in "${scripts_with_delay[@]}"; do
    # 把一行拆成「脚本」和「延时」两个变量
    read -r script delay <<< "$line"

    if [[ -f "$script" ]]; then
        gnome-terminal -- bash -c "./$script; exec bash"
        sleep "$delay"
        echo "$(date '+%H:%M:%S'): 已启动 $script (等待 ${delay} 秒)"
    else
        echo "警告: 脚本 $script 不存在"
    fi
done

echo "所有脚本已启动完成"