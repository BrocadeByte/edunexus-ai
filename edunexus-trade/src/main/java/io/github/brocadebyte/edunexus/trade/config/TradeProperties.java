package io.github.brocadebyte.edunexus.trade.config;

import lombok.Data;
import org.springframework.boot.context.properties.ConfigurationProperties;
import org.springframework.stereotype.Component;

@Data
@Component
@ConfigurationProperties(prefix = "edunexus.trade")
public class TradeProperties {
    /**
     * 单次允许购买的最大课程数量
     */
    private int maxCourseAmount = 10;
    /**
     * 订单支付的最大等待时间，单位分钟
     */
    private int payOrderTTLMinutes = 30;

    /**
     * 预下单凭证有效期，单位分钟
     */
    private int orderPreviewTTLMinutes = 15;

    /**
     * 成功下单后保留来源审计的时间，单位小时
     */
    private int orderSourceAuditTTLHours = 24;
}
