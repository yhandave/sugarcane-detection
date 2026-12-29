# Sugarcane Disease Classifier

The Flutter app sends images to the local prediction server at
`http://127.0.0.1:8000`.

## Run locally

From the repository root, install the Python environment once:

```powershell
.\setup.ps1
```

The setup script installs the packages in `requirements-training.txt`;
`requirements.txt` contains only the smaller dependencies needed by the
Vercel prediction function.

Start the prediction server in one terminal and leave it running:

```powershell
.\start_server.ps1
```

Then start the Flutter app from a second terminal:

```powershell
cd flutter_app
flutter run
```

The server must be running before selecting or capturing an image. Its health
endpoint is available at `http://127.0.0.1:8000/health`.

For a physical Android device, open the settings icon in the app and enter
the computer's current LAN address. The tablet and computer must be on the
same Wi-Fi network. The configured address is saved on the device.

Example build when the laptop has IP `192.168.1.19`:

```powershell
flutter build apk --release --dart-define=PREDICTION_SERVER_URL=http://192.168.1.19:8000
```

For an Android emulator, use `http://10.0.2.2:8000` instead:

```powershell
flutter run --dart-define=PREDICTION_SERVER_URL=http://10.0.2.2:8000
```

Before testing, start the server and verify `http://192.168.1.19:8000/health`
opens from the tablet browser. Allow Python/port 8000 through Windows
Firewall if it cannot be opened. Keep the computer and tablet on the same
network; `127.0.0.1` in an installed APK refers to the tablet, not the
computer.

If the server URL is reachable from the tablet browser but the app reports
"No route to host," disable AP/Client/Guest isolation in the Wi-Fi router
settings. Router isolation prevents devices on the same Wi-Fi from
communicating with each other.

In VS Code, run the **Run Sugarcane classifier** task to start both processes
when using an emulator or desktop.

## Deploy the web app to Vercel

The repository includes a Vercel-ready Flutter web build and an ONNX
serverless prediction API. The web app uses `/api/predict` automatically.

From the repository root:

```powershell
cd flutter_app
flutter build web --release
cd ..
npx vercel login
npx vercel --prod
```

Vercel imports the compiled app from `flutter_app/build/web` and runs
`api/predict.py` as the prediction endpoint.
