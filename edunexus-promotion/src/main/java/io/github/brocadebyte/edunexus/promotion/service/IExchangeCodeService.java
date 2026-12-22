package io.github.brocadebyte.edunexus.promotion.service;

import com.baomidou.mybatisplus.extension.service.IService;
import io.github.brocadebyte.edunexus.common.domain.dto.PageDTO;
import io.github.brocadebyte.edunexus.promotion.domain.po.Coupon;
import io.github.brocadebyte.edunexus.promotion.domain.po.ExchangeCode;
import io.github.brocadebyte.edunexus.promotion.domain.query.CodeQuery;
import io.github.brocadebyte.edunexus.promotion.domain.vo.ExchangeCodeVO;

/**
 * <p>
 * 兑换码 服务类
 * </p>
 *
 * @author 虎哥
 */
public interface IExchangeCodeService extends IService<ExchangeCode> {
    void asyncGenerateCode(Coupon coupon);

    boolean updateExchangeMark(long serialNum, boolean mark);

    PageDTO<ExchangeCodeVO> queryCodePage(CodeQuery query);

    Long exchangeTargetId(long serialNum);
}
