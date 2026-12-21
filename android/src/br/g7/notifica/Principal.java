package br.g7.notifica;

import android.app.Activity;
import android.content.Intent;
import android.content.SharedPreferences;
import android.graphics.Typeface;
import android.os.Build;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.provider.Settings;
import android.text.InputType;
import android.text.method.DigitsKeyListener;
import android.view.Gravity;
import android.view.View;
import android.widget.Button;
import android.widget.EditText;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.Switch;
import android.widget.TextView;

import java.net.Inet4Address;
import java.net.InterfaceAddress;
import java.net.NetworkInterface;
import java.util.Collections;
import java.util.Map;

public class Principal extends Activity {
    private final Handler relogio = new Handler(Looper.getMainLooper());
    private SharedPreferences p;
    private LinearLayout tela;
    private TextView estado;
    private final Runnable atualizar = new Runnable() {
        public void run() {
            if (estado != null) {
                String s = Servico.estado;
                estado.setText("●  " + s);
                estado.setTextColor(getColor(s.startsWith("Conectado") ? R.color.ok : R.color.suave));
            }
            relogio.postDelayed(this, 1000);
        }
    };

    @Override
    protected void onCreate(Bundle b) {
        super.onCreate(b);
        p = getSharedPreferences("cfg", MODE_PRIVATE);
        tela = new LinearLayout(this);
        tela.setOrientation(LinearLayout.VERTICAL);
        tela.setPadding(dp(20), dp(24), dp(20), dp(24));
        ScrollView s = new ScrollView(this);
        s.setFitsSystemWindows(true);
        s.addView(tela);
        setContentView(s);
        if (Build.VERSION.SDK_INT >= 33) {
            requestPermissions(new String[]{"android.permission.POST_NOTIFICATIONS"}, 1);
        }
        if (pareado()) {
            inicio();
            if (!p.getBoolean("pausado", false)) startForegroundService(new Intent(this, Servico.class));
        } else {
            semPar("");
        }
    }

    private boolean pareado() {
        return !p.getString("chave", "").isEmpty();
    }

    /** Tela de quem já pareou. */
    private void inicio() {
        limpar("Recebendo de " + p.getString("pc", "seu PC"));
        LinearLayout c = cartao();
        LinearLayout linha = new LinearLayout(this);
        linha.setGravity(Gravity.CENTER_VERTICAL);
        TextView rotulo = new TextView(this);
        rotulo.setText("Receber notificações");
        rotulo.setTextSize(17);
        rotulo.setTextColor(getColor(R.color.texto));
        linha.addView(rotulo, new LinearLayout.LayoutParams(0, -2, 1));
        Switch chave = new Switch(this);
        chave.setTrackDrawable(getDrawable(R.drawable.chave_trilho));
        chave.setThumbDrawable(getDrawable(R.drawable.chave_botao));
        chave.setShowText(false);
        chave.setChecked(!p.getBoolean("pausado", false));
        chave.setOnCheckedChangeListener((botao, ligado) -> {
            p.edit().putBoolean("pausado", !ligado).apply();
            if (ligado) startForegroundService(new Intent(this, Servico.class));
            else stopService(new Intent(this, Servico.class));
        });
        linha.addView(chave);
        c.addView(linha, new LinearLayout.LayoutParams(-1, dp(44)));
        fio(c);
        estado = texto(c, "", 15, R.color.suave);
        rodape("Fora de casa funciona sozinho. Não precisa instalar outro app.");

        if (!getSystemService(android.app.NotificationManager.class).areNotificationsEnabled()) {
            LinearLayout a = cartao();
            item(a, "Notificações bloqueadas. Toque para liberar   ›", R.color.perigo, () -> startActivity(
                    new Intent(Settings.ACTION_APP_NOTIFICATION_SETTINGS)
                            .putExtra(Settings.EXTRA_APP_PACKAGE, getPackageName())));
        }

        LinearLayout d = cartao();
        item(d, "Ajustes de bateria   ›", R.color.texto, () -> startActivity(
                new Intent(Settings.ACTION_IGNORE_BATTERY_OPTIMIZATION_SETTINGS)));
        rodape("Deixe este app sem restrição para não parar com a tela apagada.");

        LinearLayout f = cartao();
        item(f, "Parear de novo", R.color.perigo, () -> {
            stopService(new Intent(this, Servico.class));
            p.edit().remove("chave").remove("token").remove("pausado").apply();
            semPar("");
        });
        relogio.removeCallbacks(atualizar);
        atualizar.run();
    }

    private void semPar(String aviso) {
        limpar("Receba no celular as notificações do seu computador.");
        LinearLayout c = cartao();
        texto(c, "Abra o Notifica Celular no PC. Na mesma rede Wi-Fi, toque em Procurar. Fora dela, use a internet.", 14, R.color.suave);
        if (!aviso.isEmpty()) texto(c, aviso, 14, R.color.marca);
        botao(c, "Procurar meu PC", true, this::procurar);
        botao(c, "Parear pela internet", false, this::codigo);
        botao(c, "Digitar o IP", false, this::manual);
    }

    private void procurar() {
        limpar("Procurando seu PC...");
        new Thread(() -> {
            Map<String, String> pcs = Protocolo.procurar();
            runOnUiThread(() -> {
                if (pcs.isEmpty()) {
                    semPar("Não encontrei. Confira o Wi-Fi ou digite o IP.");
                    return;
                }
                limpar("Toque no seu computador");
                LinearLayout c = cartao();
                for (Map.Entry<String, String> pc : pcs.entrySet())
                    botao(c, pc.getKey() + "\n" + pc.getValue(), true, () -> parear(pc.getValue(), ""));
                botao(tela, "Voltar", false, () -> semPar(""));
            });
        }).start();
    }

    private void manual() {
        limpar("IP mostrado na janela do PC");
        LinearLayout c = cartao();
        EditText ip = new EditText(this);
        ip.setInputType(InputType.TYPE_CLASS_NUMBER | InputType.TYPE_NUMBER_FLAG_DECIMAL);
        ip.setKeyListener(DigitsKeyListener.getInstance("0123456789.,"));
        ip.setText(prefixo());  // os três primeiros blocos já vêm com os pontos
        ip.setSelection(ip.length());
        ip.setTextSize(22);
        ip.setTextColor(getColor(R.color.texto));
        c.addView(ip);
        botao(c, "Parear", true, () -> {
            String v = ip.getText().toString().trim().replace(',', '.');
            if (v.matches("(\\d{1,3}\\.){3}\\d{1,3}")) parear(v, "");
            else ip.setError("IP incompleto");
        });
        botao(tela, "Voltar", false, () -> semPar(""));
    }

    private String prefixo() {
        try {
            for (NetworkInterface n : Collections.list(NetworkInterface.getNetworkInterfaces())) {
                if (!n.getName().startsWith("wlan")) continue;
                for (InterfaceAddress a : n.getInterfaceAddresses())
                    if (a.getAddress() instanceof Inet4Address) {
                        String ip = a.getAddress().getHostAddress();
                        return ip.substring(0, ip.lastIndexOf('.') + 1);
                    }
            }
        } catch (Exception semRede) {
            // usa o prefixo mais comum
        }
        return "192.168.1.";
    }

    private void codigo() {
        limpar("Código mostrado no computador");
        LinearLayout c = cartao();
        EditText e = new EditText(this);
        e.setHint("ABC 123");
        e.setInputType(InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_FLAG_CAP_CHARACTERS
                | InputType.TYPE_TEXT_VARIATION_VISIBLE_PASSWORD);
        e.setTextSize(28);
        e.setGravity(Gravity.CENTER);
        e.setTextColor(getColor(R.color.texto));
        c.addView(e, new LinearLayout.LayoutParams(-1, -2));
        botao(c, "Parear", true, () -> {
            String v = e.getText().toString().replace(" ", "").replace("-", "");
            if (v.length() == 6) parear("", v);
            else e.setError("São 6 caracteres");
        });
        rodape("No computador, clique em Parear celular pela internet.");
        botao(tela, "Voltar", false, () -> semPar(""));
    }

    /** Com código, o pareamento vai pela internet; sem código, pela rede local. */
    private void parear(String ip, String codigo) {
        limpar("Pareando...");
        final String[] numeroVisto = {""};
        new Thread(() -> {
            try {
                String[] par = Protocolo.parear(ip.isEmpty() ? Protocolo.internet(codigo) : Protocolo.redeLocal(ip),
                        Build.MANUFACTURER + " " + Build.MODEL,
                        numero -> runOnUiThread(() -> {
                            numeroVisto[0] = numero;
                            limpar("Confira no computador");
                            LinearLayout c = cartao();
                            texto(c, numero, 44, R.color.texto).setGravity(Gravity.CENTER);
                            texto(c, "Se o PC mostrar o mesmo número, clique em Permitir lá.", 14, R.color.suave)
                                    .setGravity(Gravity.CENTER);
                        }));
                runOnUiThread(() -> confirmar(ip, par, numeroVisto[0]));
            } catch (Exception e) {
                runOnUiThread(() -> semPar("Não pareou: " + e.getMessage()));
            }
        }).start();
    }

    /** Só guarda o pareamento depois que a pessoa confirma o número também no celular. */
    private void confirmar(String ip, String[] par, String numero) {
        limpar("O número era este no computador?");
        LinearLayout c = cartao();
        texto(c, numero, 44, R.color.texto).setGravity(Gravity.CENTER);
        botao(c, "Sim, é o mesmo", true, () -> {
            p.edit().putString("ip", ip).putString("pc", par[2]).putString("chave", par[0])
                    .putString("token", par[1]).remove("sessao").remove("desde").remove("ntfy_id")
                    .remove("pausado").apply();
            inicio();
            startForegroundService(new Intent(this, Servico.class));
        });
        botao(c, "Não é", false, () -> semPar("Pareamento cancelado."));
    }

    private void limpar(String subtitulo) {
        estado = null;
        tela.removeAllViews();
        TextView titulo = texto(tela, "Notificações", 34, R.color.texto);
        titulo.setTypeface(Typeface.create("sans-serif", Typeface.BOLD));
        titulo.setLetterSpacing(-0.02f);
        texto(tela, subtitulo, 16, R.color.suave);
    }

    private LinearLayout cartao() {
        LinearLayout c = new LinearLayout(this);
        c.setOrientation(LinearLayout.VERTICAL);
        c.setBackgroundResource(R.drawable.cartao);
        c.setPadding(dp(16), dp(8), dp(16), dp(8));
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(-1, -2);
        lp.topMargin = dp(20);
        tela.addView(c, lp);
        return c;
    }

    private void fio(LinearLayout onde) {
        View v = new View(this);
        v.setBackgroundColor(getColor(R.color.separador));
        onde.addView(v, new LinearLayout.LayoutParams(-1, 1));
    }

    /** Explicação pequena abaixo de um grupo, como nos Ajustes do iPhone. */
    private void rodape(String t) {
        texto(tela, t, 13, R.color.suave).setPadding(dp(16), dp(6), dp(16), 0);
    }

    private void item(LinearLayout onde, String t, int cor, Runnable acao) {
        TextView v = texto(onde, t, 17, cor);
        v.setGravity(Gravity.CENTER_VERTICAL);
        v.setMinHeight(dp(44));
        v.setClickable(true);
        v.setOnClickListener(x -> acao.run());
    }

    private TextView texto(LinearLayout onde, String t, int tamanho, int cor) {
        TextView v = new TextView(this);
        v.setText(t);
        v.setTextSize(tamanho);
        v.setTextColor(getColor(cor));
        v.setPadding(0, dp(4), 0, dp(4));
        onde.addView(v, new LinearLayout.LayoutParams(-1, -2));
        return v;
    }

    private void botao(LinearLayout onde, String t, boolean principal, Runnable acao) {
        Button b = new Button(this);
        b.setText(t);
        b.setAllCaps(false);
        b.setTextSize(16);
        b.setStateListAnimator(null);
        b.setBackgroundResource(principal ? R.drawable.botao : R.drawable.botao_claro);
        b.setTextColor(principal ? 0xFFFFFFFF : getColor(R.color.marca));
        b.setPadding(dp(14), dp(12), dp(14), dp(12));
        b.setOnClickListener((View x) -> acao.run());
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(-1, -2);
        lp.topMargin = dp(10);
        onde.addView(b, lp);
    }

    private int dp(int v) {
        return (int) (v * getResources().getDisplayMetrics().density);
    }

    @Override
    protected void onResume() {
        super.onResume();
        relogio.removeCallbacks(atualizar);
        atualizar.run();
    }

    @Override
    protected void onPause() {
        super.onPause();
        relogio.removeCallbacks(atualizar);
    }
}
