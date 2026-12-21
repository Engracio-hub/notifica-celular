package br.g7.notifica;

import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.app.Service;
import android.content.Intent;
import android.content.SharedPreferences;
import android.content.pm.ServiceInfo;
import android.os.Build;
import android.os.IBinder;
import android.util.Base64;

import java.io.BufferedReader;
import java.io.ByteArrayOutputStream;
import java.io.InputStream;
import java.io.InputStreamReader;
import java.net.HttpURLConnection;
import java.net.URL;
import java.nio.charset.StandardCharsets;

import org.json.JSONArray;
import org.json.JSONObject;

/** Fica perguntando ao PC (a resposta só volta quando há novidade) e mostra cada notificação. */
public class Servico extends Service {
    static volatile String estado = "Parado";
    private volatile Thread thread;
    private volatile HttpURLConnection conexao, conexaoNuvem;
    private volatile Thread nuvem;
    private volatile boolean naRede, naNuvem;
    private volatile String ultimoErro = "";

    @Override
    public IBinder onBind(Intent i) {
        return null;
    }

    @Override
    public int onStartCommand(Intent intent, int flags, int startId) {
        NotificationManager nm = getSystemService(NotificationManager.class);
        nm.createNotificationChannel(new NotificationChannel("pc", "Notificações do PC",
                NotificationManager.IMPORTANCE_HIGH));
        nm.createNotificationChannel(new NotificationChannel("servico", "Conexão com o PC",
                NotificationManager.IMPORTANCE_MIN));
        Notification fixa = new Notification.Builder(this, "servico")
                .setSmallIcon(R.drawable.icone)
                .setContentTitle("Recebendo notificações do PC")
                .setContentIntent(abrirApp())
                .build();
        if (Build.VERSION.SDK_INT >= 29) {
            startForeground(1, fixa, ServiceInfo.FOREGROUND_SERVICE_TYPE_CONNECTED_DEVICE);
        } else {
            startForeground(1, fixa);
        }
        parar();
        thread = new Thread(this::laco);
        thread.start();
        nuvem = new Thread(this::nuvemLaco);
        estado = "Conectando...";
        nuvem.start();
        return START_STICKY;
    }

    @Override
    public void onDestroy() {
        parar();
        estado = "Parado";
    }

    private void parar() {
        if (thread != null) thread.interrupt();
        if (nuvem != null) nuvem.interrupt();
        thread = null;
        nuvem = null;
        naRede = naNuvem = false;
        for (HttpURLConnection c : new HttpURLConnection[]{conexao, conexaoNuvem})
            if (c != null) new Thread(c::disconnect).start();
    }

    private PendingIntent abrirApp() {
        return PendingIntent.getActivity(this, 0, new Intent(this, Principal.class),
                PendingIntent.FLAG_IMMUTABLE);
    }

    private boolean atual() {
        return Thread.currentThread() == thread;
    }

    /** Rede de casa: o PC responde assim que há novidade. */
    private void laco() {
        SharedPreferences p = getSharedPreferences("cfg", MODE_PRIVATE);
        String ip = p.getString("ip", "");
        String chave = p.getString("chave", ""), token = p.getString("token", "");
        if (chave.isEmpty()) {
            estado = "Pareie com o PC primeiro";
            return;
        }
        Protocolo protocolo = new Protocolo(chave, token);
        String sessao = p.getString("sessao", "");
        long desde = p.getLong("desde", 0);
        int falhas = 0;
        int espera = 0;  // a primeira consulta responde na hora, para confirmar a conexão
        while (atual()) {
            try {
                String consulta = "sessao=" + sessao + "&desde=" + desde + "&espera=" + espera;
                HttpURLConnection c = (HttpURLConnection) new URL("http://" + ip + ":8765/eventos?" + consulta)
                        .openConnection();
                conexao = c;
                c.setConnectTimeout(8000);
                c.setReadTimeout(40000);
                c.setRequestProperty("X-Auth", protocolo.assinar(System.currentTimeMillis(), consulta));
                int http = c.getResponseCode();
                if (http == 403) throw new Exception("o PC não reconhece este celular, pareie de novo");
                if (http != 200) throw new Exception("HTTP " + http);
                ByteArrayOutputStream corpo = new ByteArrayOutputStream();
                try (InputStream in = c.getInputStream()) {
                    byte[] buf = new byte[4096];
                    for (int n; (n = in.read(buf)) > 0; ) corpo.write(buf, 0, n);
                }
                JSONObject r = new JSONObject(protocolo.decifrar(
                        Base64.decode(corpo.toByteArray(), Base64.DEFAULT)));
                if (!atual()) return;
                sessao = r.getString("sessao");
                JSONArray eventos = r.getJSONArray("eventos");
                for (int i = 0; i < eventos.length(); i++) entregar(sessao, eventos.getJSONObject(i));
                desde = r.getLong("ultimo");
                p.edit().putString("sessao", sessao).putLong("desde", desde).apply();
                naRede = true;
                situacao("");
                falhas = 0;
                espera = 25;
            } catch (Exception e) {
                if (!atual()) return;
                naRede = false;
                situacao(e.getMessage());
                espera = 0;
                if (++falhas % 3 == 0) {  // o PC pode ter mudado de IP
                    String novo = Protocolo.procurar().get(p.getString("pc", ""));
                    if (novo != null && atual()) {
                        ip = novo;
                        p.edit().putString("ip", ip).apply();
                    }
                }
                try {
                    Thread.sleep(Math.min(5000L * falhas, 30000L));
                } catch (InterruptedException fim) {
                    return;
                }
            }
        }
    }

    /** Fora de casa: escuta o tópico no ntfy.sh, onde o PC publica cifrado. */
    private void nuvemLaco() {
        SharedPreferences p = getSharedPreferences("cfg", MODE_PRIVATE);
        String chave = p.getString("chave", "");
        if (chave.isEmpty()) return;
        Protocolo protocolo = new Protocolo(chave, "");
        while (Thread.currentThread() == nuvem) {
            try {
                HttpURLConnection c = (HttpURLConnection) new URL("https://ntfy.sh/" + Protocolo.topico(chave)
                        + "/json?since=" + p.getString("ntfy_id", "10m")).openConnection();
                conexaoNuvem = c;
                c.setConnectTimeout(10000);
                c.setReadTimeout(150000);  // o ntfy manda um sinal de vida bem antes disso
                if (c.getResponseCode() != 200) throw new Exception("ntfy " + c.getResponseCode());
                try (BufferedReader in = new BufferedReader(
                        new InputStreamReader(c.getInputStream(), StandardCharsets.UTF_8))) {
                    naNuvem = true;
                    situacao("");
                    for (String linha; (linha = in.readLine()) != null && Thread.currentThread() == nuvem; ) {
                        JSONObject m = new JSONObject(linha);
                        if (!"message".equals(m.optString("event"))) continue;
                        try {
                            JSONObject d = new JSONObject(protocolo.abrir(m.getString("message")));
                            entregar(d.getString("sessao"), d.getJSONObject("evento"));
                        } catch (Exception estranha) {
                            // mensagem que não foi cifrada com a nossa chave: ignora
                        }
                        p.edit().putString("ntfy_id", m.getString("id")).apply();
                    }
                }
            } catch (Exception semInternet) {
                // tenta de novo abaixo
            }
            if (Thread.currentThread() != nuvem) return;
            naNuvem = false;
            situacao("");
            try {
                Thread.sleep(10000);
            } catch (InterruptedException fim) {
                return;
            }
        }
    }

    private void situacao(String erro) {
        if (erro != null && !erro.isEmpty()) ultimoErro = erro;
        estado = naRede ? "Conectado ao PC (rede local)\n" + (naNuvem ? "Fora de casa: pronto" : "Fora de casa: sem internet")
                : naNuvem ? "Conectado pela internet" : "Sem conexão: " + ultimoErro;
    }

    /** A mesma notificação pode chegar pelos dois caminhos; mostra uma vez só. */
    private synchronized void entregar(String sessao, JSONObject e) throws Exception {
        SharedPreferences p = getSharedPreferences("cfg", MODE_PRIVATE);
        String marca = "," + sessao + ":" + e.getLong("id") + ",";
        String vistos = p.getString("vistos", ",");
        if (vistos.contains(marca)) return;
        mostrar(e);
        vistos += marca.substring(1);
        if (vistos.length() > 8000) vistos = vistos.substring(vistos.indexOf(',', vistos.length() - 6000));
        p.edit().putString("vistos", vistos).apply();
    }

    private void mostrar(JSONObject e) throws Exception {
        String texto = e.getString("texto");
        Notification n = new Notification.Builder(this, "pc")
                .setSmallIcon(R.drawable.icone)
                .setContentTitle(e.getString("titulo"))
                .setContentText(texto)
                .setSubText(e.getString("app"))
                .setStyle(new Notification.BigTextStyle().bigText(texto))
                .setWhen(e.getLong("hora") * 1000)
                .setShowWhen(true)
                .setAutoCancel(true)
                .setContentIntent(abrirApp())
                .build();
        getSystemService(NotificationManager.class).notify((int) (System.nanoTime() & 0x7fffffff), n);
    }
}
