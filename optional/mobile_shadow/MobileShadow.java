package org.offerwatch.lab;

import static org.junit.Assert.*;
import static org.robolectric.Shadows.shadowOf;
import android.app.*;
import android.content.Intent;
import android.os.*;
import android.provider.Settings;
import android.view.*;
import android.widget.*;

import org.junit.*;
import org.junit.runner.RunWith;
import org.robolectric.*;
import org.robolectric.annotation.*;
import org.robolectric.android.controller.ActivityController;
import org.robolectric.shadows.*;

@RunWith(RobolectricTestRunner.class)
@Config(sdk={33,35,36})
@LooperMode(LooperMode.Mode.PAUSED)
public final class MobileShadow {
    private static final String POST = android.Manifest.permission.POST_NOTIFICATIONS;
    private MainActivity a;
    private ActivityController<MainActivity> activity;

    @After public void tearDown() {
        if (activity != null) activity.close();
    }
    private ShadowAlarmManager am;
    private ShadowNotificationManager nm;

    @Before public void setup() {
        Application app = RuntimeEnvironment.getApplication();
        Settings.Global.putInt(app.getContentResolver(), Settings.Global.BOOT_COUNT, 1);
        shadowOf(app).denyPermissions(POST);
        activity = Robolectric.buildActivity(MainActivity.class);
        a = activity.setup().get();
        assertEquals(35, a.getApplicationInfo().targetSdkVersion);
        am = shadowOf(a.getSystemService(AlarmManager.class));
        nm = shadowOf(Wake.manager(a));
        ShadowAlarmManager.setAutoSchedule(false);
    }

    private Button button(String name) {
        for (View v : a.getWindow().getDecorView().getTouchables()) {
            if (v instanceof Button && ((Button)v).getText().toString().contains(name)) return (Button)v;
        }
        throw new AssertionError(name);
    }
    @Test public void permission() {
        button("모의 알림").performClick();
        assertArrayEquals(new String[]{POST}, shadowOf(a).getLastRequestedPermission().requestedPermissions);
        assertEquals(0, am.getScheduledAlarms().size());
        assertEquals(0,nm.size());
    }

    private String state() {
        return Wake.data(a).getString("state","new");
    }

    private void permit() {
        shadowOf(a.getApplication()).grantPermissions(POST);
        nm.setNotificationsEnabled(true);
        assertTrue(Wake.allowed(a));
    }

    private ShadowAlarmManager.ScheduledAlarm arm() {
        permit();
        button("모의 알림").performClick();
        assertEquals("armed",state());
        Wake.arm(a,true);
        assertEquals(1,am.getScheduledAlarms().size());
        ShadowAlarmManager.ScheduledAlarm alarm = am.peekNextScheduledAlarm();
        assertEquals(AlarmManager.ELAPSED_REALTIME,alarm.getType());
        assertEquals(Wake.data(a).getLong("start",-1),alarm.getTriggerAtMs());
        assertTrue(shadowOf(alarm.operation).isImmutable());
        assertEquals(Wake.class.getName(),intent(alarm).getComponent().getClassName());
        return alarm;
    }

    private Intent intent(ShadowAlarmManager.ScheduledAlarm alarm) {
        return shadowOf(alarm.operation).getSavedIntent();
    }

    private void fire(ShadowAlarmManager.ScheduledAlarm alarm,long delta) {
        long step=alarm.getTriggerAtMs()-SystemClock.elapsedRealtime()+delta;
        assertTrue(step>=0);
        ShadowSystemClock.advanceBy(step, java.util.concurrent.TimeUnit.MILLISECONDS);
        am.fireAlarm(alarm);
        shadowOf(Looper.getMainLooper()).idle();
    }

    private Notification posted() {
        assertEquals("posted",state());
        assertEquals(1,nm.size());
        assertTrue(Wake.registered(a));
        return nm.getNotification(Wake.TAG,Wake.ID);
    }

    @Test public void grantDoesNotArm() {
        button("모의 알림").performClick();
        permit();
        assertEquals("new",state());
        assertTrue(am.getScheduledAlarms().isEmpty());
        arm();
    }

    @Test public void timelyAlarmAndAnswer() {
        ShadowAlarmManager.ScheduledAlarm alarm=arm();
        Intent replay=intent(alarm);
        assertEquals(0,nm.size());
        fire(alarm,1200);
        Notification n=posted();
        String marker=Integer.toString(Wake.data(a).getInt("marker",-1));
        assertEquals("OfferWatch · UTC · "+marker,n.extras.getCharSequence(Notification.EXTRA_TITLE).toString());
        assertEquals("모의 할인 · 배송비 포함 90,000원",n.extras.getCharSequence(Notification.EXTRA_TEXT).toString());
        assertEquals(Notification.VISIBILITY_SECRET,n.visibility);
        assertEquals(Wake.CHANNEL,n.getChannelId());
        assertEquals(Rule.DURATION-1200-1500,n.getTimeoutAfter());
        new Wake().onReceive(a,replay);
        assertEquals(1,nm.size());
        Wake.check(a,marker);
        assertEquals("correct",state());
        assertEquals(0,nm.size());
        new Wake().onReceive(a,replay);
        assertEquals(0,nm.size());
    }

    @Test public void alarmWhileActivityStopped() {
        ShadowAlarmManager.ScheduledAlarm alarm=arm();
        activity.pause().stop();
        fire(alarm,5000);
        posted();
        Wake.finish(a,"stopped");
        assertFalse(Wake.registered(a));
    }

    @Test public void staleIntentFromPreviousOptIn() {
        Intent old=intent(arm());
        button("승인 철회").performClick();
        ShadowAlarmManager.ScheduledAlarm fresh=arm();
        assertNotEquals(old.getData(),intent(fresh).getData());
        ShadowSystemClock.advanceBy(Rule.WAIT,java.util.concurrent.TimeUnit.MILLISECONDS);
        new Wake().onReceive(a,old);
        assertEquals(0,nm.size());
        assertEquals("armed",state());
        fire(fresh,0);
        posted();
    }

    @Test public void ineligibleCart() {
        button("무료 배송").performClick();
        fire(arm(),0);
        assertEquals("declined",state());
        assertEquals(0,nm.size());
    }

    @Test public void revokeBeforeAlarm() {
        Intent pending=intent(arm());
        button("승인 철회").performClick();
        assertTrue(am.getScheduledAlarms().isEmpty());
        new Wake().onReceive(a,pending);
        assertEquals("stopped",state());
        assertEquals(0,nm.size());
    }

    @Test public void disabledBeforeWake() {
        ShadowAlarmManager.ScheduledAlarm alarm=arm();
        nm.setNotificationsEnabled(false);
        fire(alarm,0);
        assertEquals("denied",state());
        assertEquals(0,nm.size());
    }

    @Test public void restoredAfterReboot() {
        ShadowAlarmManager.ScheduledAlarm alarm=arm();
        Settings.Global.putInt(a.getContentResolver(),Settings.Global.BOOT_COUNT,2);
        new Wake().onReceive(a,intent(alarm));
        assertEquals("expired",state());
        assertEquals(0,nm.size());
    }

    @Test public void wrongAnswerOnlyOnce() {
        fire(arm(),0);
        posted();
        String trueMarker=Integer.toString(Wake.data(a).getInt("marker",-1));
        Wake.check(a,"00");
        Wake.check(a,trueMarker);
        assertEquals("incorrect",state());
        assertEquals(0,nm.size());
    }

    @Test public void withheldAtMargin() {
        ShadowAlarmManager.ScheduledAlarm alarm=arm();
        ShadowSystemClock.advanceBy(Rule.WAIT+Rule.DURATION-Rule.MARGIN,java.util.concurrent.TimeUnit.MILLISECONDS);
        new Wake().onReceive(a,intent(alarm));
        assertEquals("expired",state());
        assertEquals(0,nm.size());
    }

    @Test public void expirationOnReturn() {
        fire(arm(),0);
        posted();
        ShadowSystemClock.advanceBy(Rule.DURATION,java.util.concurrent.TimeUnit.MILLISECONDS);
        Wake.expire(a);
        assertEquals("expired",state());
        assertEquals(0,nm.size());
    }
}
