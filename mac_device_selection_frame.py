"""
macOS device selection frame — replaces the ADB-based DeviceSelectionFrame
with a UI for configuring the game window region.
"""
import json
import customtkinter as ctk

from mac_device_manager import auto_detect_game_window, _load_config, _save_config


class MacDeviceSelectionFrame(ctk.CTkFrame):
    def __init__(self, master, on_device_selected):
        super().__init__(master)
        self.on_device_selected = on_device_selected

        self.grid_columnconfigure(0, weight=1)

        # Progress bar (hidden by default)
        self.progress_bar = ctk.CTkProgressBar(self)
        self.progress_bar.configure(mode="indeterminate")
        self.progress_bar.grid(row=6, column=0, padx=20, pady=(10, 0), sticky="ew")
        self.progress_bar.grid_remove()

        # Title
        ctk.CTkLabel(
            self, text="macOS Mode", font=("Arial", 16, "bold")
        ).grid(row=0, column=0, pady=(20, 5))

        ctk.CTkLabel(
            self,
            text="Configure the Monster Legends game window region.",
            font=("Arial", 12),
        ).grid(row=1, column=0, pady=(0, 10))

        # Content frame
        self.content_frame = ctk.CTkFrame(self)
        self.content_frame.grid(row=2, column=0, padx=20, sticky="nsew")
        self.content_frame.grid_columnconfigure(1, weight=1)

        # Region fields
        config = _load_config()
        region = config.get("game_region", {"x": 0, "y": 0, "width": 1280, "height": 720})

        labels = ["X:", "Y:", "Width:", "Height:"]
        keys = ["x", "y", "width", "height"]
        self.region_entries = {}
        for i, (label, key) in enumerate(zip(labels, keys)):
            ctk.CTkLabel(self.content_frame, text=label, font=("Arial", 12)).grid(
                row=i, column=0, padx=(10, 5), pady=3, sticky="e"
            )
            entry = ctk.CTkEntry(self.content_frame, width=120)
            entry.insert(0, str(region.get(key, 0)))
            entry.grid(row=i, column=1, padx=(0, 10), pady=3, sticky="ew")
            self.region_entries[key] = entry

        # Auto-detect button
        self.detect_btn = ctk.CTkButton(
            self, text="Auto-Detect Window", command=self._auto_detect
        )
        self.detect_btn.grid(row=3, column=0, padx=20, pady=(10, 5), sticky="ew")

        # Connect button
        self.connect_btn = ctk.CTkButton(
            self, text="Connect", command=self._connect, fg_color="green"
        )
        self.connect_btn.grid(row=4, column=0, padx=20, pady=5, sticky="ew")

        # Status
        self.status = ctk.CTkLabel(self, text="", text_color="orange")
        self.status.grid(row=5, column=0, pady=10)

    def _auto_detect(self):
        region = auto_detect_game_window()
        if region:
            for key, entry in self.region_entries.items():
                entry.delete(0, "end")
                entry.insert(0, str(region[key]))
            self.status.configure(
                text="Window detected!", text_color="green"
            )
        else:
            self.status.configure(
                text="Could not find Monster Legends window.\nMake sure it is open and visible.",
                text_color="orange",
            )

    def _connect(self):
        try:
            region = {
                key: int(entry.get()) for key, entry in self.region_entries.items()
            }
        except ValueError:
            self.status.configure(text="All values must be integers.", text_color="red")
            return

        if region["width"] <= 0 or region["height"] <= 0:
            self.status.configure(text="Width and height must be positive.", text_color="red")
            return

        # Save config
        config = _load_config()
        config["game_region"] = region
        _save_config(config)

        # Pass None as serial — MacDeviceManager ignores it
        self.on_device_selected(None)

    def disable_connect_btns(self):
        self.detect_btn.configure(state="disabled")
        self.connect_btn.configure(state="disabled")
        for entry in self.region_entries.values():
            entry.configure(state="disabled")

    def enable_connect_btns(self):
        self.detect_btn.configure(state="normal")
        self.connect_btn.configure(state="normal")
        for entry in self.region_entries.values():
            entry.configure(state="normal")

    def show_loading(self, message="Connecting..."):
        self.status.configure(text=message, text_color="white")
        self.progress_bar.grid()
        self.progress_bar.start()
        self.update()

    def hide_loading(self):
        self.progress_bar.stop()
        self.progress_bar.grid_remove()
        self.update()
