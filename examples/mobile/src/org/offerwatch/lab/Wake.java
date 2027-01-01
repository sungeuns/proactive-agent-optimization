package org.offerwatch.lab;

import android.app.AlarmManager;
import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;
import android.net.Uri;
import android.os.SystemClock;
import android.provider.Settings;
import android.service.notification.StatusBarNotification;
import java.security.SecureRandom;
import java.util.UUID;

/** All calls are serialized on the main thread. Only a private explicit alarm enters onReceive. */
public final class Wake extends BroadcastReceiver {
    static final String CHANNEL="ow_watch", TAG="UTC";
    static final int ID=49;

    static SharedPreferences data(Context c) {
        return c.getSharedPreferences("local_trial", Context.MODE_PRIVATE);
    }
    static int boot(Context c) {
        return Settings.Global.getInt(c.getContentResolver(),Settings.Global.BOOT_COUNT,-1);
    }
    static boolean current(Context c) {
        int value=boot(c);
        return value>=0 && data(c).getInt("boot",-2)==value;
    }
    static NotificationManager manager(Context c) {
        return c.getSystemService(NotificationManager.class);
    }
    static void channel(Context c) {
        NotificationChannel ch=new NotificationChannel(CHANNEL,"모의 할인",NotificationManager.IMPORTANCE_DEFAULT);
        ch.setDescription("직접 승인한 모의 할인 한 건을 알립니다.");
        ch.enableVibration(false);
        ch.setSound(null,null);
        ch.setLockscreenVisibility(Notification.VISIBILITY_SECRET);
        manager(c).createNotificationChannel(ch);
    }
    static boolean allowed(Context c) {
        NotificationChannel ch=manager(c).getNotificationChannel(CHANNEL);
        return ch!=null && ch.getImportance()!=NotificationManager.IMPORTANCE_NONE
                && manager(c).areNotificationsEnabled();
    }
    static boolean registered(Context c) {
        for (StatusBarNotification n:manager(c).getActiveNotifications())
            if (n.getId()==ID && TAG.equals(n.getTag())) return true;
        return false;
    }
    static PendingIntent alarm(Context c, String key) {
        return PendingIntent.getBroadcast(c,ID,new Intent(c,Wake.class)
                    .setData(Uri.parse("owtrial:"+key)),PendingIntent.FLAG_IMMUTABLE);
    }
    static void finish(Context c, String state) {
        SharedPreferences p=data(c);
        String key=p.getString("key","");
        p.edit().putString("state",state).remove("marker").remove("key").commit();
        if (!key.isEmpty()) c.getSystemService(AlarmManager.class).cancel(alarm(c,key));
        manager(c).cancel(TAG,ID);
    }
    static void expire(Context c) {
        SharedPreferences p=data(c);
        String state=p.getString("state","new");
        if ("posting".equals(state)) finish(c,"uncertain");
        else if ("armed".equals(state)||"posted".equals(state)) {
            long t=SystemClock.elapsedRealtime();
            if (!current(c)||t>=p.getLong("end",0)||t<p.getLong("start",0)-Rule.WAIT)
                finish(c,"expired");
        }
    }
    static void arm(Context c, boolean free) {
        if (!allowed(c) || boot(c)<0) return;
        expire(c);
        SharedPreferences p=data(c);
        String state=p.getString("state","new");
        if ("armed".equals(state)||"posted".equals(state)) return;
        finish(c,"new");
        long t=SystemClock.elapsedRealtime()+Rule.WAIT;
        String key=UUID.randomUUID().toString();
        int marker=10+new SecureRandom().nextInt(90);
        if (!p.edit().clear().putString("state","armed").putString("key",key)
                .putInt("boot",boot(c)).putLong("start",t).putLong("end",t+Rule.DURATION)
                .putBoolean("free",free).putInt("marker",marker).commit()) {
            finish(c,"uncertain"); return;
        }
        try {
            c.getSystemService(AlarmManager.class).set(AlarmManager.ELAPSED_REALTIME,t,alarm(c,key));
        } catch (RuntimeException failure) { finish(c,"uncertain"); }
    }
    @Override public void onReceive(Context c,Intent intent) {
        SharedPreferences p=data(c);
        String key=p.getString("key","");
        if (key.isEmpty() || !("owtrial:"+key).equals(intent.getDataString())) return;
        long now=SystemClock.elapsedRealtime();
        long start=p.getLong("start",0), end=p.getLong("end",0);
        int total=Rule.total(p.getBoolean("free",false),99000,15000);
        String decision=Rule.decide(p.getString("state","new"),start,end,now,current(c),allowed(c),total);
        if ("ignore".equals(decision)||"wait".equals(decision)) return;
        if (!p.edit().putLong("wake",now-start).putString("state",decision).commit()) {
            finish(c,"uncertain"); return;
        }
        if (!"posting".equals(decision)) { finish(c,decision); return; }
        try {
            // Never replay an uncertain send. Neither this return nor the system list proves display.
            Notification.Builder b=new Notification.Builder(c,CHANNEL)
                    .setSmallIcon(android.R.drawable.ic_dialog_info)
                    .setContentTitle("OfferWatch · UTC · "+p.getInt("marker",0))
                    .setContentText("모의 할인 · 배송비 포함 90,000원")
                    .setContentIntent(PendingIntent.getActivity(c,ID,new Intent(c,MainActivity.class)
                            .addFlags(Intent.FLAG_ACTIVITY_CLEAR_TOP),PendingIntent.FLAG_IMMUTABLE))
                    .setOnlyAlertOnce(true).setLocalOnly(true).setShowWhen(false)
                    .setVisibility(Notification.VISIBILITY_SECRET);
            long request=SystemClock.elapsedRealtime();
            if (!allowed(c)||request>=end-Rule.MARGIN) { finish(c,"withheld"); return; }
            manager(c).notify(TAG,ID,b.setTimeoutAfter(end-request-1500).build());
            if (!p.edit().putString("state","posted").putLong("send",request-start).commit())
                finish(c,"uncertain");
        } catch (RuntimeException failure) { finish(c,"uncertain"); }
    }
    static void check(Context c,String input) {
        expire(c);
        SharedPreferences p=data(c);
        long start=p.getLong("start",0), now=SystemClock.elapsedRealtime();
        if (!"posted".equals(p.getString("state","new"))) return;
        boolean correct=Rule.accepts("posted",start,p.getLong("end",0),now,p.getInt("marker",0),input);
        p.edit().putLong("answer",now-start).commit();
        finish(c,correct?"correct":"incorrect");
    }
}
