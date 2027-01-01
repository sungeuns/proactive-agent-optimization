import com.icegreen.greenmail.util.GreenMail;
import com.icegreen.greenmail.util.ServerSetup;
import java.io.*;
import java.nio.charset.StandardCharsets;

/** Private in-memory test inboxes, SMTP and IMAP only. Closing stdin shuts down both. */
public final class InboxLab {
    public static void main(String[] args) throws Exception {
        PrintStream ready = System.out;
        System.setOut(new PrintStream(OutputStream.nullOutputStream()));
        BufferedReader controls = new BufferedReader(new InputStreamReader(System.in, StandardCharsets.US_ASCII));
        GreenMail server = new GreenMail(new ServerSetup[] {
            new ServerSetup(0, "127.0.0.1", ServerSetup.PROTOCOL_SMTP).setMaxDataSize(1048576),
            new ServerSetup(0, "127.0.0.1", ServerSetup.PROTOCOL_IMAP)
        });
        try {
            server.start();
            int count = args.length == 0 ? 2 : Integer.parseInt(args[0]);
            if (count != 2 && count != 8) throw new IOException("Unexpected lab size");
            for (int i = 0; i < count; ++i) {
                String address = "buyer" + i + "@example.invalid";
                String token = controls.readLine();
                if (token == null || !token.matches("[0-9a-f]{48}")) throw new IOException("Missing setup");
                server.setUser(address, address, token);
            }
            ready.println(server.getSmtp().getPort() + " " + server.getImap().getPort());
            ready.flush();
            controls.readLine();
        } finally {
            server.stop();
        }
    }
}
