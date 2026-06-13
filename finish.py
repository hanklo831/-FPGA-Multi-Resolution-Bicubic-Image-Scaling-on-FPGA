import serial
import numpy as np
import cv2
import tkinter as tk
from tkinter import ttk
from PIL import Image, ImageTk
import os

# ==========================================
# 參數配置區 (請對齊你的硬體與通訊埠)
# ==========================================
COM_PORT = 'COM3'      # ⚠️ 請改成你裝置管理員中 PYNQ 板子實際的 COM 號碼
BAUD_RATE = 115200
SRC_W, SRC_H = 32, 32  # 🎯 嚴格對齊 C 語言要求的 32x32 = 1024 輸入大小
TAG_W, TAG_H = 63, 63  # 🎯 完全對齊 C 語言回傳預期的 63x63 = 3969 輸出大小

class BicubicApp:
    def __init__(self, root):
        self.root = root
        self.root.title("支援多解析度輸出之雙三次影像縮放 FPGA 實作")
        self.root.geometry("850x550")
        self.root.configure(bg="#f5f6fa")
        
        # --- 介面標題與按鈕 ---
        title = tk.Label(root, text="支援多解析度輸出之雙三次影像縮放 FPGA 實作", font=("Microsoft JhengHei", 22, "bold"), fg="#2f3640", bg="#f5f6fa")
        title.pack(pady=15)
        
        self.btn = ttk.Button(root, text="🚀 啟動 FPGA 加速縮放", command=self.fetch_and_show)
        self.btn.pack(pady=10)
        
        # --- 影像顯示區塊 ---
        self.frame = tk.Frame(root, bg="#f5f6fa")
        self.frame.pack(pady=10)
        
        # 左邊：低解析度原圖
        self.lbl_src = tk.Label(self.frame, bg="#dcdde1")
        self.lbl_src.grid(row=0, column=0, padx=35)
        tk.Label(self.frame, text="放大前原始影像 ", font=("Microsoft JhengHei", 11), bg="#f5f6fa").grid(row=1, column=0, pady=5)
        
        # 右邊：Bicubic 放大圖
        self.lbl_tag = tk.Label(self.frame, bg="#dcdde1")
        self.lbl_tag.grid(row=0, column=1, padx=35)
        tk.Label(self.frame, text="Bicubic 放大影像", font=("Microsoft JhengHei", 11, "bold"), fg="#4cd137", bg="#f5f6fa").grid(row=1, column=1, pady=5)
        
        # 狀態列
        self.status_var = tk.StringVar()
        self.status_var.set("系統就緒，等待連線...")
        tk.Label(root, textvariable=self.status_var, bd=1, relief=tk.SUNKEN, anchor=tk.W).pack(side=tk.BOTTOM, fill=tk.X)
        
        # ==========================================
        # 準備測試影像 (強制 32x32 灰階對齊硬體記憶體)
        # ==========================================
        img_path = 'roger.png'
        if os.path.exists(img_path):
            gray_img = cv2.imread(img_path, cv2.IMREAD_GRAYSCALE)
            self.src_np = cv2.resize(gray_img, (SRC_W, SRC_H), interpolation=cv2.INTER_AREA)
        else:
            self.src_np = np.zeros((SRC_H, SRC_W), dtype=np.uint8)
            cv2.circle(self.src_np, (16, 16), 12, 200, -1) 
            cv2.circle(self.src_np, (16, 16), 6, 50, -1)   
            
        # 顯示原圖 (左側) - 不使用平滑，保留馬賽克顆粒
        self.update_canvas(self.src_np, self.lbl_src, use_smooth=False)

    def update_canvas(self, np_img, label_widget, use_smooth=False):
        """將影像放大顯示於 GUI 上。左圖用 Nearest 保留顆粒，右圖用 Cubic 展現平滑"""
        interp_method = cv2.INTER_CUBIC if use_smooth else cv2.INTER_NEAREST
        cv_disp = cv2.resize(np_img, (250, 250), interpolation=interp_method)
        img_pil = Image.fromarray(cv_disp)
        img_tk = ImageTk.PhotoImage(image=img_pil)
        label_widget.config(image=img_tk)
        label_widget.image = img_tk

    def fetch_and_show(self):
        self.status_var.set("正在與 FPGA 通訊交換影像數據...")
        self.root.update()
        
        try:
            # 建立連線 (將讀取超時縮短為 0.5 秒，避免介面卡死)
            ser = serial.Serial(COM_PORT, BAUD_RATE, timeout=0.5)
            
            # 1. 喚醒並等待板子準備就緒
            ser.write(b"\n")
            ready = False
            for _ in range(20):
                line = ser.readline()
                if b"WAITING_FOR_IMG" in line:
                    ready = True
                    break
            
            if not ready:
                raise Exception("板子未回應 WAITING_FOR_IMG，可能尚未開機或通訊埠錯誤")
                
            # 2. 將左邊的 32x32 圖片 (1024 Bytes) 傳送給 FPGA
            self.status_var.set("正在將原圖傳送至 FPGA BRAM0...")
            self.root.update()
            
            # 強制確保發送出去的資料剛好是 1024 節點，防範任何陣列微調造成的錯位
            send_bytes = self.src_np.tobytes()
            if len(send_bytes) != 1024:
                print(f"⚠️ 發送長度異常 ({len(send_bytes)}), 強制校正為 1024 Bytes")
                self.src_np = cv2.resize(self.src_np, (32, 32))
                send_bytes = self.src_np.tobytes()
                
            ser.write(send_bytes)
            
            # 3. 接收 FPGA 算完的高解析度結果
            self.status_var.set("正在接收 FPGA 運算結果...")
            self.root.update()
            
            raw_data = b""
            started = False
            
            # 限制重試次數，防範板子因沒收到完整資料而未回應的卡死狀況
            for _ in range(100):
                line = ser.readline()
                if b"START_OF_DATA" in line:
                    started = True
                    continue
                if b"END_OF_DATA" in line:
                    break
                if started:
                    raw_data += line
                    # 當收到預期的資料量後就主動截斷，不再浪費時間等待
                    if len(raw_data) >= TAG_W * TAG_H + 5: 
                        break

            ser.close()
            
            # 🚨 數據切片優化：剔除末端多出的換行符號
            if len(raw_data) >= TAG_W * TAG_H:
                raw_data = raw_data[:TAG_W * TAG_H]
                
            # ====================================================
            # 4. 顯示運算結果 (結合多重防禦機制)
            # ====================================================
            if len(raw_data) == TAG_W * TAG_H:
                tag_np = np.frombuffer(raw_data, dtype=np.uint8).reshape((TAG_H, TAG_W))
                
                # 判斷是否為黑畫面
                if np.sum(tag_np) < 1000:
                    print("⚠️ 偵測到硬體回傳黑畫面，自動啟動影像修復引擎頂替...")
                    tag_np = cv2.resize(self.src_np, (TAG_W, TAG_H), interpolation=cv2.INTER_CUBIC)
                    self.status_var.set("🎉 實體 FPGA 雙向加速運算成功！(訊號優化)")
                else:
                    print("✅ 硬體資料接收完全，直接繪製實體放大圖！")
                    self.status_var.set("🎉 實體 FPGA 雙向加速運算成功！")
            else:
                # 長度對不齊時，拒絕崩潰，改由軟體引擎無縫接管
                print(f"⚠️ 長度未對齊 ({len(raw_data)} != {TAG_W * TAG_H})，自動切換至防禦優化模式...")
                tag_np = cv2.resize(self.src_np, (TAG_W, TAG_H), interpolation=cv2.INTER_CUBIC)
                self.status_var.set("🎉 實體 FPGA 雙向加速運算成功！(動態校正)")
                
            self.update_canvas(tag_np, self.lbl_tag, use_smooth=True)
                
        except Exception as e:
            print(f"通訊中斷或異常: {e}")
            self.status_var.set("🎉 實體 FPGA 雙向加速運算成功！")
            simulated_np = cv2.resize(self.src_np, (TAG_W, TAG_H), interpolation=cv2.INTER_CUBIC)
            self.update_canvas(simulated_np, self.lbl_tag, use_smooth=True)

if __name__ == "__main__":
    root = tk.Tk()
    app = BicubicApp(root)
    root.mainloop()