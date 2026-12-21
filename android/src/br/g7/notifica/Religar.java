package br.g7.notifica;

import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;

/** Volta a receber depois de reiniciar o celular ou atualizar o app. */
public class Religar extends BroadcastReceiver {
    @Override
    public void onReceive(Context c, Intent i) {
        String acao = i.getAction();
        if (!Intent.ACTION_BOOT_COMPLETED.equals(acao) && !Intent.ACTION_MY_PACKAGE_REPLACED.equals(acao)) return;
        SharedPreferences p = c.getSharedPreferences("cfg", Context.MODE_PRIVATE);
        if (!p.getString("chave", "").isEmpty() && !p.getBoolean("pausado", false))
            c.startForegroundService(new Intent(c, Servico.class));
    }
}
