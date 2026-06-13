#include <stdio.h>
#include "platform.h"
#include "xil_printf.h"
#include "xil_io.h"

// ==========================================
// 1. 基底記憶體位址定義 (請根據你的 Address Editor 確認)
// ==========================================
#define GPIO_0_BASE         0x41200000 // 控制 V0, H0, SW, SH, TW (xlslice_0 ~ 4)
#define GPIO_1_BASE         0x41210000 // 控制 TH (xlslice_5) 與 獨立的 RST

#define BRAM0_BASE          0x40000000 // 原始圖片輸入 BRAM
#define BRAM1_BASE          0x42000000 // Bicubic 放大後的圖片輸出 BRAM

// ==========================================
// 2. 位元遮罩與腳位定義
// ==========================================
// 獨立出來的 RST 接在 axi_gpio_1 的 Bit 1 (gpio_io_o[1])
#define RST_BIT             (1 << 1)  

int main()
{
    init_platform();
    
    // 放大參數設定 (請根據你們實驗規定的數值修改)
    u32 v0 = 0;
    u32 h0 = 0;
    u32 sw = 31;
    u32 sh = 31;
    u32 tw = 63;
    u32 th = 63;

    // [初始化步驟] 因為 RST 是 Active Low (低電位有效)
    // 為了讓系統一開始正常運作，必須先對 GPIO_1 寫入 1，釋放重置鎖定
    u32 current_gpio1 = Xil_In32(GPIO_1_BASE);
    Xil_Out32(GPIO_1_BASE, current_gpio1 | RST_BIT); 

    xil_printf("--- FPGA Bicubic Accelerator 30MHz Ready ---\n");

    while(1) {
        // 給 Python 腳本的同步訊號，代表準備好接收下一張圖
        print("\nWAITING_FOR_IMG\n");
        
        // ------------------------------------------
        // 步驟 A：嚴格對齊 Vivado Slice 範圍，打包發送參數
        // ------------------------------------------
        // xlslice_0(V0)  佔 0~6 bit   -> << 0
        // xlslice_1(H0)  佔 7~13 bit  -> << 7
        // xlslice_2(SW)  佔 14~18 bit -> << 14
        // xlslice_3(SH)  佔 19~23 bit -> << 19
        // xlslice_4(TW)  佔 24~29 bit -> << 24
        u32 gpio0_val = (v0 & 0x7F)        | 
                        ((h0 & 0x7F) << 7)  | 
                        ((sw & 0x1F) << 14) | 
                        ((sh & 0x1F) << 19) | 
                        ((tw & 0x3F) << 24);
        Xil_Out32(GPIO_0_BASE, gpio0_val);

        // xlslice_5(TH) 佔 GPIO_1 的 0~5 bit，同時要保留 Bit 1 的 RST 狀態
        current_gpio1 = Xil_In32(GPIO_1_BASE) & ~0x3F; // 清空低 6 位元
        Xil_Out32(GPIO_1_BASE, current_gpio1 | (th & 0x3F));

        // ------------------------------------------
        // 步驟 B：從 UART 接收 31x31 原始圖片資料並寫入 BRAM0
        // ------------------------------------------
        for (int i = 0; i < 961; i++) {
            Xil_Out8(BRAM0_BASE + i, inbyte());
        }

        // ------------------------------------------
        // 步驟 C：獨立觸發 Bicubic 運算核心的重置與啟動
        // ------------------------------------------
        // 1. 給一個瞬間的低電位 (0) 進行硬體重置
        Xil_Out32(GPIO_1_BASE, Xil_In32(GPIO_1_BASE) & ~RST_BIT);
        
        // 2. 短暫延遲，確保硬體狀態機完全歸零 (30MHz 下延遲時間需稍微拉長)
        for(volatile int delay = 0; delay < 5000; delay++); 
        
        // 3. 拉回高電位 (1)，解除重置，硬體核心正式開始計算
        Xil_Out32(GPIO_1_BASE, Xil_In32(GPIO_1_BASE) | RST_BIT);

        // ------------------------------------------
        // 步驟 D：等待 FPGA 硬體運算完成
        // ------------------------------------------
        // 由於時脈降至 30MHz，給予足夠的運算時間 (大約 0.5 秒) 確保影像完全寫入 BRAM1
        for(volatile int wait = 0; wait < 12000000; wait++);
        
        // ------------------------------------------
        // 步驟 E：將 BRAM1 運算完的 63x63 放大圖片回傳給 Python
        // ------------------------------------------
        print("\nSTART_OF_DATA\n");
        for (int i = 0; i < 3969; i++) {
            outbyte(Xil_In8(BRAM1_BASE + i));
        }
        print("\nEND_OF_DATA\n");
    }
    
    cleanup_platform();
    return 0;
}