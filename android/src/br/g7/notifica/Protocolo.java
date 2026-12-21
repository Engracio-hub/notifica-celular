package br.g7.notifica;

import java.io.ByteArrayOutputStream;
import java.io.InputStream;
import java.net.DatagramPacket;
import java.net.DatagramSocket;
import java.net.HttpURLConnection;
import java.net.InetAddress;
import java.net.InterfaceAddress;
import java.net.NetworkInterface;
import java.net.URL;
import java.nio.charset.StandardCharsets;
import java.security.KeyFactory;
import java.security.KeyPair;
import java.security.KeyPairGenerator;
import java.security.MessageDigest;
import java.security.SecureRandom;
import java.security.spec.ECGenParameterSpec;
import java.security.spec.X509EncodedKeySpec;
import java.util.Base64;
import java.util.Collections;
import java.util.LinkedHashMap;
import java.util.Map;
import javax.crypto.Cipher;
import javax.crypto.KeyAgreement;
import javax.crypto.spec.GCMParameterSpec;
import javax.crypto.spec.SecretKeySpec;

/** Busca, pareamento e cifra; espelha o nucleo.py. Sem nada de Android, para testar no PC. */
public final class Protocolo {
    public final SecretKeySpec chave;
    public final String token;

    public Protocolo(String chaveHex, String token) {
        byte[] b = new byte[chaveHex.length() / 2];
        for (int i = 0; i < b.length; i++) b[i] = (byte) Integer.parseInt(chaveHex.substring(2 * i, 2 * i + 2), 16);
        chave = new SecretKeySpec(b, "AES");
        this.token = token;
    }

    public String decifrar(byte[] dados) throws Exception {
        Cipher c = Cipher.getInstance("AES/GCM/NoPadding");
        c.init(Cipher.DECRYPT_MODE, chave, new GCMParameterSpec(128, dados, 0, 12));
        return new String(c.doFinal(dados, 12, dados.length - 12), StandardCharsets.UTF_8);
    }

    /** Tópico do ntfy deste pareamento; igual ao fora.py. */
    public static String topico(String chaveHex) throws Exception {
        byte[] b = new Protocolo(chaveHex, "").chave.getEncoded();
        return "nc" + hex(sha("topico".getBytes(StandardCharsets.US_ASCII), b)).substring(0, 32);
    }

    /** Abre a mensagem "NC1:..." que veio pelo ntfy. */
    public String abrir(String mensagem) throws Exception {
        return decifrar(Base64.getDecoder().decode(mensagem.substring(4)));
    }

    /** Cabeçalho X-Auth: prova que temos a chave sem mandá-la pela rede. */
    public String assinar(long n, String consulta) throws Exception {
        javax.crypto.Mac m = javax.crypto.Mac.getInstance("HmacSHA256");
        m.init(new SecretKeySpec(token.getBytes(StandardCharsets.US_ASCII), "HmacSHA256"));
        return n + ":" + hex(m.doFinal((n + "|" + consulta).getBytes(StandardCharsets.UTF_8)));
    }

    /** Procura PCs na rede local: nome -> IP. */
    public static Map<String, String> procurar() {
        Map<String, String> achados = new LinkedHashMap<>();
        try (DatagramSocket s = new DatagramSocket()) {
            s.setBroadcast(true);
            s.setSoTimeout(500);
            byte[] pergunta = "NOTIFICA?".getBytes(StandardCharsets.US_ASCII);
            for (int vez = 0; vez < 4; vez++) {
                enviar(s, pergunta, InetAddress.getByName("255.255.255.255"));
                for (NetworkInterface n : Collections.list(NetworkInterface.getNetworkInterfaces()))
                    for (InterfaceAddress a : n.getInterfaceAddresses())
                        if (a.getBroadcast() != null) enviar(s, pergunta, a.getBroadcast());
                try {
                    while (true) {
                        DatagramPacket r = new DatagramPacket(new byte[200], 200);
                        s.receive(r);
                        String t = new String(r.getData(), 0, r.getLength(), StandardCharsets.UTF_8);
                        if (t.startsWith("NOTIFICA!")) achados.put(t.substring(9), r.getAddress().getHostAddress());
                    }
                } catch (java.net.SocketTimeoutException fim) {
                    if (!achados.isEmpty()) break;
                }
            }
        } catch (Exception semRede) {
            // devolve o que achou
        }
        return achados;
    }

    private static void enviar(DatagramSocket s, byte[] dados, InetAddress para) {
        try {
            s.send(new DatagramPacket(dados, dados.length, para, 8765));
        } catch (Exception interfaceSemDifusao) {
            // tenta as outras
        }
    }

    public interface Numero {
        void mostrar(String numero);
    }

    /** Leva uma etapa do pareamento ao PC e traz a resposta. */
    public interface Canal {
        String enviar(String passo, String json) throws Exception;
    }

    public static Canal redeLocal(String ip) {
        return (passo, json) -> post("http://" + ip + ":8765/" + passo, json);
    }

    /** Sem estar na mesma rede: os dois se encontram num tópico do ntfy derivado do código. */
    public static Canal internet(String codigo) throws Exception {
        String limpo = codigo.replace(" ", "").replace("-", "").toUpperCase(java.util.Locale.ROOT);
        String url = "https://ntfy.sh/ncp" + hex(sha(("parear" + limpo).getBytes(StandardCharsets.US_ASCII))).substring(0, 32);
        java.util.Set<String> vistas = new java.util.HashSet<>();
        return (passo, json) -> {
            String pedido = json.substring(0, json.length() - 1) + ",\"passo\":\"" + passo + "\"}";
            post(url, "NCP:C:" + Base64.getEncoder().encodeToString(pedido.getBytes(StandardCharsets.UTF_8)));
            HttpURLConnection c = (HttpURLConnection) new URL(url + "/json?since=10m").openConnection();
            c.setConnectTimeout(10000);
            c.setReadTimeout(100000);
            long fim = System.currentTimeMillis() + 100000;
            try (java.io.BufferedReader in = new java.io.BufferedReader(
                    new java.io.InputStreamReader(c.getInputStream(), StandardCharsets.UTF_8))) {
                for (String l; System.currentTimeMillis() < fim && (l = in.readLine()) != null; ) {
                    int i = l.indexOf("\"message\":\"NCP:S:");
                    if (i < 0) continue;
                    String b = l.substring(i + 17, l.indexOf('"', i + 17)).replace("\\/", "/");
                    if (!vistas.add(b)) continue;
                    String r = new String(Base64.getDecoder().decode(b), StandardCharsets.UTF_8);
                    if (r.contains("\"erro\"")) throw new Exception("pedido recusado ou vencido no PC");
                    return r;
                }
            } finally {
                c.disconnect();
            }
            throw new Exception("o PC não respondeu. Confira o código");
        };
    }

    /** Devolve {chave, token, nome do PC} depois que o PC clicar em Permitir. */
    public static String[] parear(Canal canal, String nome, Numero tela) throws Exception {
        KeyPairGenerator g = KeyPairGenerator.getInstance("EC");
        g.initialize(new ECGenParameterSpec("secp256r1"));
        KeyPair meu = g.generateKeyPair();
        byte[] minha = meu.getPublic().getEncoded();
        byte[] nonce = new byte[16];
        new SecureRandom().nextBytes(nonce);
        Base64.Encoder b64 = Base64.getEncoder();

        String limpo = nome.replace("\\", "").replace("\"", "").replace("<", "");
        String r = canal.enviar("parear1", "{\"compromisso\":\"" + b64.encodeToString(sha(minha, nonce))
                + "\",\"nome\":\"" + limpo + "\"}");
        byte[] dele = Base64.getDecoder().decode(campo(r, "publica"));
        byte[] nonceDele = Base64.getDecoder().decode(campo(r, "nonce"));
        KeyAgreement k = KeyAgreement.getInstance("ECDH");
        k.init(meu.getPrivate());
        k.doPhase(KeyFactory.getInstance("EC").generatePublic(new X509EncodedKeySpec(dele)), true);
        byte[] z = k.generateSecret();
        byte[] t = juntar(minha, dele, nonce, nonceDele);
        byte[] s = sha("sas".getBytes(StandardCharsets.US_ASCII), t);
        long n = (((s[0] & 0xffL) << 24) | ((s[1] & 0xff) << 16) | ((s[2] & 0xff) << 8) | (s[3] & 0xff)) % 1000000;
        tela.mostrar(String.format("%03d %03d", n / 1000, n % 1000));

        canal.enviar("parear2", "{\"id\":\"" + campo(r, "id") + "\",\"publica\":\"" + b64.encodeToString(minha)
                + "\",\"nonce\":\"" + b64.encodeToString(nonce) + "\"}");
        return new String[]{hex(sha("chave".getBytes(StandardCharsets.US_ASCII), z, t)),
                hex(sha("token".getBytes(StandardCharsets.US_ASCII), z, t)), campo(r, "pc")};
    }

    private static String campo(String json, String nome) {
        int i = json.indexOf('"', json.indexOf(':', json.indexOf("\"" + nome + "\"")) ) + 1;
        return json.substring(i, json.indexOf('"', i)).replace("\\/", "/");
    }

    private static String post(String url, String corpo) throws Exception {
        HttpURLConnection c = (HttpURLConnection) new URL(url).openConnection();
        c.setConnectTimeout(8000);
        c.setReadTimeout(100000);
        c.setDoOutput(true);
        byte[] b = corpo.getBytes(StandardCharsets.UTF_8);
        c.setFixedLengthStreamingMode(b.length);
        c.getOutputStream().write(b);
        int http = c.getResponseCode();
        if (http == 403) throw new Exception("pedido recusado ou vencido no PC");
        if (http != 200) throw new Exception("HTTP " + http);
        try (InputStream in = c.getInputStream()) {
            ByteArrayOutputStream o = new ByteArrayOutputStream();
            byte[] buf = new byte[1024];
            for (int lidos; (lidos = in.read(buf)) > 0; ) o.write(buf, 0, lidos);
            return o.toString("UTF-8");
        }
    }

    private static byte[] juntar(byte[]... partes) {
        ByteArrayOutputStream o = new ByteArrayOutputStream();
        for (byte[] p : partes) o.write(p, 0, p.length);
        return o.toByteArray();
    }

    private static byte[] sha(byte[]... partes) throws Exception {
        return MessageDigest.getInstance("SHA-256").digest(juntar(partes));
    }

    private static String hex(byte[] b) {
        StringBuilder s = new StringBuilder();
        for (byte x : b) s.append(String.format("%02x", x & 0xff));
        return s.toString();
    }
}
