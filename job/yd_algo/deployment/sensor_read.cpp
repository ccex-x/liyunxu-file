#define _GNU_SOURCE
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include <net/if.h>
#include <sys/ioctl.h>
#include <sys/socket.h>
#include <sys/time.h>
#include <linux/can.h>
#include <linux/can/raw.h>
#include <stdint.h>
#include <inttypes.h>
#include <getopt.h>
#include <errno.h>
#include <ctype.h> // 用于toupper函数

#define SENSOR_NUM_PER_BUS 20
#define RESP_TIMEOUT_MS 15
#define CMD_ID(sensor_id) (CAN_EFF_FLAG | 0x00010000 | ((sensor_id) & 0xFF))
#define RESP_ID(sensor_id) (CAN_EFF_FLAG | 0x00000001 | (((sensor_id) & 0xFF) << 16))

typedef struct {
    uint8_t can_bus;
    uint32_t sensor_id;
    int16_t raw_gyro[3]; // X1, Y1, Z1 (陀螺仪)
    int16_t raw_acc[3];  // X2, Y2, Z2 (加速度计)
    int16_t raw_mag[3];  // X3, Y3, Z3 (磁力计)
    uint64_t timestamp;
} SensorData;

// 打印使用说明
void print_usage(const char *prog_name) {
    printf("Usage: %s [OPTIONS]\n", prog_name);
    printf("Options:\n");
    printf("  --can <bus>      Specify CAN bus to use (0 for can0, 1 for can1)\n");
    printf("                   Can be specified multiple times for multiple buses\n");
    printf("  --sensor_no <id> Specify sensor ID to read (e.g. C1, D4)\n");
    printf("                   Can be specified multiple times for multiple sensors\n");
    printf("  --output <file>  Save sensor data to CSV file\n");
    printf("  -f <freq>        Sampling frequency in Hz (default: 10)\n");
    printf("  -h, --help       Show this help message\n");
    printf("\nExample:\n");
    printf("  %s --can 0 --sensor_no C1 --sensor_no C2 -f 20 --output sensor_data.csv\n", prog_name);
}

int init_can_socket(const char *ifname) {
    int s = socket(PF_CAN, SOCK_RAW, CAN_RAW);
    if (s < 0) {
        perror("Socket creation failed");
        return -1;
    }

    struct sockaddr_can addr;
    struct ifreq ifr;
    strncpy(ifr.ifr_name, ifname, IFNAMSIZ);

    if (ioctl(s, SIOCGIFINDEX, &ifr) < 0) {
        perror("Ioctl failed");
        close(s);
        return -1;
    }

    addr.can_family = AF_CAN;
    addr.can_ifindex = ifr.ifr_ifindex;

    if (bind(s, (struct sockaddr *)&addr, sizeof(addr)) < 0) {
        perror("Bind failed");
        close(s);
        return -1;
    }

    return s;
}

void parse_response(const struct can_frame *frame, SensorData *sensor) {
    uint8_t data_type = frame->data[7];
    int16_t *target = NULL;

    switch(data_type) {
        case 0x01:  // 陀螺仪 (X1, Y1, Z1)
            target = sensor->raw_gyro;
            break;
        case 0x02:  // 加速度计 (X2, Y2, Z2)
            target = sensor->raw_acc;
            break;
        case 0x03:  // 磁力计 (X3, Y3, Z3)
            target = sensor->raw_mag;
            break;
        default:
            return;
    }

    for(int i = 0; i < 3; i++) {
        target[i] = (frame->data[i*2] << 8) | frame->data[i*2+1];
    }
}

void print_sensor_data(const SensorData *s) {
    printf("Sensor[%s-%02X]: ", s->can_bus ? "CAN1" : "CAN0", s->sensor_id);
    printf("Gyro=[%6d %6d %6d] ", s->raw_gyro[0], s->raw_gyro[1], s->raw_gyro[2]);
    printf("Acc=[%6d %6d %6d] ", s->raw_acc[0], s->raw_acc[1], s->raw_acc[2]);
    printf("Mag=[%6d %6d %6d]\n", s->raw_mag[0], s->raw_mag[1], s->raw_mag[2]);
}

// 保存传感器数据到CSV文件
void save_sensor_data(FILE *csv_file, const SensorData *s) {
    if (!csv_file) return;

    fprintf(csv_file, "%d,%X,%" PRIu64 ",%d,%d,%d,%d,%d,%d,%d,%d,%d\n",
            s->can_bus, s->sensor_id, s->timestamp,
            s->raw_gyro[0], s->raw_gyro[1], s->raw_gyro[2],  // X1, Y1, Z1
            s->raw_acc[0], s->raw_acc[1], s->raw_acc[2],     // X2, Y2, Z2
            s->raw_mag[0], s->raw_mag[1], s->raw_mag[2]);    // X3, Y3, Z3

    fflush(csv_file); // 立即刷新缓冲区，确保数据写入磁盘
}

void process_sensor(int sock, SensorData *sensor) {
    struct can_frame cmd_frame = {
        .can_id = CMD_ID(sensor->sensor_id),
        .can_dlc = 1,
        .data = {0}
    };

    // 发送命令
    if (write(sock, &cmd_frame, sizeof(cmd_frame)) < 0) {
        perror("Send failed");
        return;
    }

    // 接收响应
    int resp_count = 0;
    while (resp_count < 3) {
        fd_set fds;
        FD_ZERO(&fds);
        FD_SET(sock, &fds);

        struct timeval timeout = {0, RESP_TIMEOUT_MS * 1000};
        int ret = select(sock+1, &fds, NULL, NULL, &timeout);

        if (ret > 0) {
            struct can_frame resp;
            if (read(sock, &resp, sizeof(resp)) > 0) {
                if ((resp.can_id & CAN_EFF_MASK) == (RESP_ID(sensor->sensor_id) & CAN_EFF_MASK)) {
                    parse_response(&resp, sensor);
                    resp_count++;
                }
            }
        } else if (ret == 0) {
            // 超时处理
            resp_count++;
        }
    }
}

// 将传感器ID字符串转换为十六进制值
uint32_t parse_sensor_id(const char *id_str) {
    if (strlen(id_str) != 2) {
        fprintf(stderr, "Invalid sensor ID format: %s. Must be 2 characters (e.g. C1)\n", id_str);
        return 0;
    }

    // 转换第一个字符（字母部分）
    char letter = toupper(id_str[0]);
    if (letter < 'C' || letter > 'D') {
        fprintf(stderr, "Invalid sensor letter: %c. Must be C or D\n", letter);
        return 0;
    }

    // 转换第二个字符（数字部分）
    char num_char = id_str[1];
    if (num_char < '0' || num_char > '9') {
        fprintf(stderr, "Invalid sensor number: %c. Must be 0-9\n", num_char);
        return 0;
    }

    uint32_t base = (letter == 'C') ? 0xC0 : 0xD0;
    return base + (num_char - '0');
}

int main(int argc, char *argv[]) {
    // gcc -o sensor_reader can.c -Wall -Wextra
    // 默认处理两个总线
    int process_bus[2] = {0, 0}; // [0] for can0, [1] for can1
    int bus_count = 0;
    char *output_file = NULL;
    FILE *csv_fp = NULL;

    // 传感器选择
    uint32_t selected_sensors[SENSOR_NUM_PER_BUS * 2] = {0}; // 存储用户选择的传感器ID
    int selected_sensor_count = 0; // 用户选择的传感器数量
    int process_all_sensors = 1;   // 默认处理所有传感器

    // 采样频率控制
    uint64_t sampling_interval_us = 100000; // 默认间隔 100ms (10Hz)

    // 解析命令行参数
    static struct option long_options[] = {
        {"can", required_argument, 0, 'c'},
        {"sensor_no", required_argument, 0, 's'},
        {"output", required_argument, 0, 'o'},
        {"help", no_argument, 0, 'h'},
        {0, 0, 0, 0}
    };

    int opt;
    int option_index = 0;
    while ((opt = getopt_long(argc, argv, "c:s:o:f:h", long_options, &option_index)) != -1) {
        if (opt == -1) break;

        switch (opt) {
            case 'c': // --can 参数
                if (optarg) {
                    int bus = atoi(optarg);
                    if (bus == 0 || bus == 1) {
                        if (process_bus[bus] == 0) {
                            process_bus[bus] = 1;
                            bus_count++;
                        }
                    } else {
                        fprintf(stderr, "Invalid bus number: %s. Must be 0 or 1.\n", optarg);
                        return EXIT_FAILURE;
                    }
                }
                break;

            case 's': // --sensor_no 参数
                if (optarg) {
                    uint32_t sensor_id = parse_sensor_id(optarg);
                    if (sensor_id >= 0xC1 && sensor_id <= 0xD4) {
                        selected_sensors[selected_sensor_count++] = sensor_id;
                        process_all_sensors = 0; // 用户指定了传感器，不再处理所有传感器
                    } else {
                        fprintf(stderr, "Invalid sensor ID: %s. Must be C1-C9 or D0-D4\n", optarg);
                    }
                }
                break;

            case 'o': // --output 参数
                output_file = optarg;
                break;

            case 'f': // 采样频率
                if (optarg) {
                    float freq = atof(optarg);
                    if (freq > 0 && freq <= 200) {
                        sampling_interval_us = (uint64_t)(1000000.0 / freq);
                        printf("Sampling frequency set to %.1f Hz (interval: %" PRIu64 " us)\n",
                               freq, sampling_interval_us);
                    } else {
                        fprintf(stderr, "Invalid sampling frequency: %s. Must be 0.1-100 Hz\n", optarg);
                    }
                }
                break;

            case 'h': // 帮助
            case '?':
            default:
                print_usage(argv[0]);
                return EXIT_SUCCESS;
        }
    }

    // 如果没有指定总线，默认处理两个
    if (bus_count == 0) {
        process_bus[0] = 1;
        process_bus[1] = 1;
        bus_count = 2;
        printf("No buses specified. Processing both CAN0 and CAN1.\n");
    }

    // 如果没有指定传感器，处理所有传感器
    if (process_all_sensors) {
        printf("No sensors specified. Processing all sensors (C1-D4).\n");
        for (int i = 0; i < SENSOR_NUM_PER_BUS; i++) {
            selected_sensors[i] = 0xC1 + i;
        }
        selected_sensor_count = SENSOR_NUM_PER_BUS;
    }

    // 打开CSV文件并写入表头
    if (output_file) {
        csv_fp = fopen(output_file, "w");
        if (!csv_fp) {
            fprintf(stderr, "Failed to open output file: %s (%s)\n",
                    output_file, strerror(errno));
        } else {
            // 写入CSV表头
            fprintf(csv_fp, "can,sensor_no,timestamp,X1,Y1,Z1,X2,Y2,Z2,X3,Y3,Z3\n");
            fflush(csv_fp);
            printf("Saving data to: %s\n", output_file);
        }
    }

    // 初始化CAN总线socket
    int can_sockets[2] = {-1, -1};
    if (process_bus[0]) {
        can_sockets[0] = init_can_socket("can0");
        if (can_sockets[0] < 0) {
            fprintf(stderr, "Failed to initialize CAN0 socket\n");
        } else {
            printf("CAN0 initialized successfully\n");
        }
    }

    if (process_bus[1]) {
        can_sockets[1] = init_can_socket("can1");
        if (can_sockets[1] < 0) {
            fprintf(stderr, "Failed to initialize CAN1 socket\n");
        } else {
            printf("CAN1 initialized successfully\n");
        }
    }

    // 检查至少有一个总线可用
    if ((process_bus[0] && can_sockets[0] < 0) &&
        (process_bus[1] && can_sockets[1] < 0)) {
        fprintf(stderr, "No valid CAN buses available\n");
        if (csv_fp) fclose(csv_fp);
        return EXIT_FAILURE;
    }

    // 打印选择的传感器
    printf("Processing %d sensors: ", selected_sensor_count);
    for (int i = 0; i < selected_sensor_count; i++) {
        printf("%02X ", selected_sensors[i]);
    }
    printf("\n");

    while (1) {
        struct timeval loop_start, loop_end;
        gettimeofday(&loop_start, NULL);

        // 处理每个启用的总线
        for (int bus = 0; bus < 2; bus++) {
            if (!process_bus[bus] || can_sockets[bus] < 0) continue;

            // 处理当前总线上的每个选中的传感器
            for (int i = 0; i < selected_sensor_count; i++) {
                SensorData sensor = {
                    .can_bus = bus,
                    .sensor_id = selected_sensors[i],
                    .raw_gyro = {0},
                    .raw_acc = {0},
                    .raw_mag = {0}
                };

                process_sensor(can_sockets[bus], &sensor);

                struct timeval tv;
                gettimeofday(&tv, NULL);
                sensor.timestamp = (uint64_t)tv.tv_sec * 1000 + tv.tv_usec / 1000;

                // 打印到控制台
                print_sensor_data(&sensor);

                // 保存到CSV文件
                save_sensor_data(csv_fp, &sensor);
            }
        }

        // 计算实际耗时并调整延迟
        gettimeofday(&loop_end, NULL);
        uint64_t elapsed_us = (loop_end.tv_sec - loop_start.tv_sec) * 1000000 +
                             (loop_end.tv_usec - loop_start.tv_usec);

        if (elapsed_us < sampling_interval_us) {
            usleep(sampling_interval_us - elapsed_us);
        } else {
            fprintf(stderr, "Warning: Processing time (%" PRIu64 " us) exceeds sampling interval (%" PRIu64 " us)\n",
                    elapsed_us, sampling_interval_us);
        }
    }

    // 清理资源
    for (int bus = 0; bus < 2; bus++) {
        if (can_sockets[bus] >= 0) {
            close(can_sockets[bus]);
        }
    }

    if (csv_fp) fclose(csv_fp);

    return 0;
}